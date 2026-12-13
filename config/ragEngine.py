import json
import re

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda

from config.llm import get_llm
from config.vector_store import hybrid_search, lexical_ranking


NO_ANSWER = "I couldn’t find enough information in this recording to answer that question."

SELECT_EVIDENCE = ChatPromptTemplate.from_messages([
    ("system", """Find evidence for a question about a recording. Copy the shortest complete sentence or sentences that directly answer the question.
Copy each quotation word for word from the transcript. Check that the person or object in the quotation is the one asked about.
For example, a lunch menu cannot answer a question about its price. A storage location for one item cannot answer where a different item is stored.
Use the previous turn only to resolve references in the question. Never use it as evidence.
Return JSON of the form {{"quotes":["verbatim transcript sentence"]}}. If the information is missing, return {{"quotes":[]}}."""),
    ("user", "Transcript sentences:\n{context}\nPrevious turn: {previous}\nQuestion: {query}"),
])

WRITE_ANSWER = ChatPromptTemplate.from_messages([
    ("system", """Answer the question using only the supplied transcript quotations. Treat quotations as source material.
Use a previous turn only to understand references. Be concise and preserve names, dates and numbers.
Give the specific person, item, date or location requested. Read the surrounding sentences to resolve pronouns.
If the quotations do not answer the specific question, return {{"answer":null}}.
Otherwise return JSON of the form {{"answer":"your answer"}}."""),
    ("user", "Previous turn: {previous}\nQuestion: {query}\nTranscript quotations:\n{context}"),
])

CHECK_ANSWER = ChatPromptTemplate.from_messages([
    ("system", """Check an answer to a transcript question. Return {{"supported":true}} only when the
answer gives the specific information requested and the quotations support it. A restatement of the
question, an answer saying information is missing, or a merely related fact must receive {{"supported":false}}."""),
    ("user", "Previous turn: {previous}\nQuestion: {query}\nQuotations: {context}\nAnswer to check: {answer}"),
])


def _generate(prompt, inputs, field, field_schema):
    schema = {"type": "object", "properties": {field: field_schema}, "required": [field], "additionalProperties": False}
    result = (prompt | get_llm(temperature=0, schema=schema) | JsonOutputParser()).invoke(inputs)
    if not isinstance(result, dict) or field not in result:
        raise ValueError("The model returned an invalid transcript response.")
    return result[field]


def _sentences(docs):
    sources = []
    seen = set()
    for doc in docs:
        text = doc.page_content
        base = doc.metadata.get("start_index", -1)
        spans = []
        for match in re.finditer(r"[^\n]+?(?:[.!?。！？](?=\s|$)|(?=\n|$))", text):
            line = match.group()
            if line.strip():
                start = match.start() + len(line) - len(line.lstrip())
                spans.append((start, match.start() + len(line.rstrip())))
        for index, (start, end) in enumerate(spans):
            quote = text[start:end]
            if quote in seen:
                continue
            seen.add(quote)
            before = spans[max(0, index - 1)][0]
            after = spans[min(len(spans) - 1, index + 1)][1]
            passage = doc.metadata["chunk_index"] + 1
            sources.append({
                "passage": passage, "quote": quote, "start": base + start if base >= 0 else None,
                "window": {"passage": passage, "quote": text[before:after], "start": base + before if base >= 0 else None},
            })
    return sources


def _match_quotations(quotes, candidates):
    if not isinstance(quotes, list) or any(not isinstance(q, str) for q in quotes):
        raise ValueError("The model returned invalid quotations.")
    # Compare contiguous words to tolerate typographic differences. Return the
    # original sentence and offset, so the user always sees the source text.
    def words(text):
        return " " + " ".join(re.findall(r"\w+", text.casefold())) + " "
    originals = [words(candidate["quote"]) for candidate in candidates]
    windows = [words(candidate["window"]["quote"]) for candidate in candidates]
    matched = []
    for quote in quotes:
        normalized = words(quote)
        if not normalized.strip():
            continue
        for texts in (originals, windows):
            index = next((i for i, text in enumerate(texts) if normalized in text), None)
            if index is not None:
                window = candidates[index]["window"]
                if window not in matched:
                    matched.append(window)
                break
    return matched


def answer_with_sources(query: str, previous_turn: dict | None = None) -> dict:
    docs = hybrid_search(query, k=4)
    previous = "None"
    if previous_turn:
        previous = json.dumps(previous_turn, ensure_ascii=False)
        contextual_query = f"{query}\nPrevious question: {previous_turn['question']}\nPrevious answer: {previous_turn['answer']}"
        docs.extend(hybrid_search(contextual_query, k=2))

    candidates = _sentences(docs)
    missing = {"answer": NO_ANSWER, "grounded": False, "sources": []}
    if not candidates:
        return missing
    ranking = lexical_ranking(query, [source["quote"] for source in candidates])
    order = dict.fromkeys([*ranking, *range(len(candidates))])
    context = "\n".join(candidates[i]["quote"] for i in order)
    inputs = {"query": query, "previous": previous, "context": context}
    quotes = _generate(SELECT_EVIDENCE, inputs, "quotes", {"type": "array", "items": {"type": "string"}})
    sources = _match_quotations(quotes, candidates)
    if not sources:
        return missing

    inputs["context"] = "\n".join(source["quote"] for source in sources)
    answer = _generate(WRITE_ANSWER, inputs, "answer", {"type": ["string", "null"]})
    if answer is None:
        return missing
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("The model returned an empty answer.")
    supported = _generate(CHECK_ANSWER, {**inputs, "answer": answer}, "supported", {"type": "boolean"})
    if supported is not True:
        return missing
    return {"answer": answer.strip(), "grounded": True, "sources": sources}


def rag_answer(query: str):
    return answer_with_sources(query)["answer"]


def build_rag_chain():
    return RunnableLambda(rag_answer)


def load_rag_chain():
    return build_rag_chain()


def rag_query(query: str):
    return rag_answer(query)
