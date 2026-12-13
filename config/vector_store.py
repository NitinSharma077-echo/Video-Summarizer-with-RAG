import os
import math
import re
from collections import Counter
import chromadb
from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.documents import Document
from config.settings import provider_key

load_dotenv()

CHROMA_PATH = os.getenv("CHROMA_PATH", "vector_store")
COLLECTION_NAME = os.getenv("CHROMA_COLLECTION_NAME", "transcript_collection")

os.makedirs(CHROMA_PATH, exist_ok=True)


def get_embedding():
    openai_api_key = provider_key("OPENAI_API_KEY")
    if openai_api_key:
        embedding_model = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
        return OpenAIEmbeddings(
            model=embedding_model,
            api_key=openai_api_key,
        )
    try:
        from langchain_community.embeddings import HuggingFaceEmbeddings
        embedding_model = os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
        return HuggingFaceEmbeddings(
            model_name=embedding_model,
            cache_folder="./model",
        )
    except Exception as e:
        raise RuntimeError(f"OpenAI API key missing and local embeddings not available: {e}")


_UNSET = object()
_chroma_client_cache = _UNSET


def get_chroma_client():
    # Cached: creating a CloudClient opens a fresh connection to Chroma, and
    # this is called several times per request (build/load/delete).
    global _chroma_client_cache
    if _chroma_client_cache is not _UNSET:
        return _chroma_client_cache

    api_key = provider_key("CHROMA_API_KEY") or provider_key("Vector_DB")
    tenant = (os.getenv("CHROMA_TENANT") or "52fb452f-1e38-40f1-a701-d99c7dd5eecc").strip()
    database = (os.getenv("CHROMA_DATABASE") or "RAG").strip()

    if not api_key or api_key == "YOUR_API_KEY":
        # No cloud credentials -> always use the local persistent store.
        _chroma_client_cache = None
        return None

    try:
        client = chromadb.CloudClient(
            api_key=api_key,
            tenant=tenant,
            database=database,
        )
    except Exception as e:
        # Transient network/auth blip: don't cache, so the next request retries
        # instead of being stuck on the local store for the whole process life.
        print(f"Chroma Cloud unavailable ({type(e).__name__}). Using the local persistent store.")
        return None

    _chroma_client_cache = client
    return client


# The API serializes changes to its one active analysis. Stage the next index
# in the other slot so failed embeddings cannot invalidate the current chat.
_active_store = None
_active_name = None
_indexed_docs = []


def _client():
    return get_chroma_client() or chromadb.PersistentClient(path=CHROMA_PATH)


def _drop_if_present(client, name):
    try:
        client.delete_collection(name)
    except chromadb.errors.NotFoundError:
        pass


def delete_vector_store():
    global _active_store, _active_name, _indexed_docs
    if _active_store is None:
        client = _client()
        for name in (COLLECTION_NAME, f"{COLLECTION_NAME}_next"):
            _drop_if_present(client, name)
    else:
        _active_store.delete_collection()
    _active_store = _active_name = None
    _indexed_docs = []


def build_vector_store(transcript: str):
    global _active_store, _active_name, _indexed_docs
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=500, chunk_overlap=50, add_start_index=True,
        separators=["\n\n", "\n", r"(?<=[.!?。！？])\s+", " ", ""], is_separator_regex=True,
    )
    docs = splitter.create_documents([transcript])
    for index, doc in enumerate(docs):
        doc.metadata["chunk_index"] = index
    name = f"{COLLECTION_NAME}_next" if _active_name == COLLECTION_NAME else COLLECTION_NAME
    client = _client()
    embeddings = get_embedding()
    _drop_if_present(client, name)
    try:
        staged = Chroma.from_documents(docs, embeddings, client=client, collection_name=name)
        if _active_store is not None:
            _active_store.delete_collection()
        else:
            # A process restart can leave the second slot on disk.
            _drop_if_present(client, f"{COLLECTION_NAME}_next")
    except Exception:
        _drop_if_present(client, name)
        raise
    _active_store, _active_name, _indexed_docs = staged, name, docs
    return staged


def load_vector_store() -> Chroma:
    if _active_store is not None:
        return _active_store
    return Chroma(client=_client(), collection_name=COLLECTION_NAME, embedding_function=get_embedding())


def get_retriever(vector_store: Chroma, k: int = 4):
    return vector_store.as_retriever(
        search_type='similarity',
        search_kwargs={"k": k},
    )


def search_vector_store(query, k=4):
    vector_store = load_vector_store()
    retriever = get_retriever(vector_store, k)
    return retriever.invoke(query)


def lexical_ranking(query, texts):
    """BM25 rank positions for passages containing terms from the question."""
    terms = set(re.findall(r"\w+", query.casefold()))
    counts = [Counter(re.findall(r"\w+", text.casefold())) for text in texts]
    lengths = [count.total() for count in counts]
    if not sum(lengths):
        return []
    avg_length = sum(lengths) / len(lengths)
    frequencies = Counter(term for count in counts for term in terms.intersection(count))
    scores = []
    for index, count in enumerate(counts):
        score = 0.0
        normalization = 1.2 * (0.25 + 0.75 * lengths[index] / avg_length)
        for term in terms.intersection(count):
            df = frequencies[term]
            idf = math.log1p((len(counts) - df + 0.5) / (df + 0.5))
            score += idf * count[term] * 2.2 / (count[term] + normalization)
        if score:
            scores.append((index, score))
    return [index for index, _ in sorted(scores, key=lambda pair: -pair[1])]


def hybrid_search(query, k=4, weight=0.5):
    store = load_vector_store()
    corpus = _indexed_docs
    if not corpus:
        rows = store.get(include=["documents", "metadatas"])
        corpus = [Document(page_content=text, metadata=meta) for text, meta in zip(rows["documents"], rows["metadatas"])]
    dense = store.similarity_search(query, k=k * 2)
    sparse = lexical_ranking(query, [doc.page_content for doc in corpus])[:k * 2]
    scores = Counter()
    docs = {}
    for ranking, share in ((dense, weight), ([corpus[i] for i in sparse], 1 - weight)):
        for rank, doc in enumerate(ranking, 1):
            key = doc.metadata["chunk_index"]
            docs[key] = doc
            scores[key] += share / (60 + rank)
    return [docs[key] for key, _ in scores.most_common(k)]
