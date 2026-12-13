# Video Insight Studio — Video/Audio Summarizer with RAG

Upload a video/audio file **or** paste a public video URL and get an AI‑generated
**title, summary, key points, action items, and key moments** — then **chat with
the video** using Retrieval‑Augmented Generation (RAG) grounded in its own
transcript. Export the full report as a PDF, or download the original media, from
the results page.

- **Live frontend:** https://video-summarizer-with-rag.onrender.com
- **Live backend (API):** https://video-summarizer-with-rag-backend1.onrender.com
- **API docs (Swagger):** https://video-summarizer-with-rag-backend1.onrender.com/docs

## Run the local RAG application

With the project dependencies, ffmpeg and Ollama installed, start Ollama and
install a chat model with `ollama pull qwen2.5:1.5b`. The local transcription
and embedding providers require `openai-whisper` and `sentence-transformers`
in the project virtual environment. First use requires downloading their model
weights unless they are already cached.

From the project root on Windows, build the interface and start the studio.

```powershell
npm.cmd --prefix frontend run build
.\venv\Scripts\python.exe main.py --local
```

Open [the local studio](http://127.0.0.1:8000). Upload a recording, ask a
question, then expand **Transcript evidence** under the answer. Selecting a
passage opens the transcript and highlights the exact quotation. The report
URL reopens the active analysis after a refresh. The server supports one
active recording, and report links expire on replacement, reset or restart.

---

## Table of contents

1. [What this product is](#1-what-this-product-is)
2. [What you can do with it (use cases)](#2-what-you-can-do-with-it-use-cases)
3. [How it works — end to end](#3-how-it-works--end-to-end)
4. [Architecture](#4-architecture)
5. [Technology stack and why](#5-technology-stack-and-why)
6. [Project structure — every file explained](#6-project-structure--every-file-explained)
7. [Request lifecycle walkthroughs](#7-request-lifecycle-walkthroughs)
8. [API reference](#8-api-reference)
9. [Configuration / environment variables](#9-configuration--environment-variables)
10. [Local development](#10-local-development)
11. [Deployment (Render)](#11-deployment-render)
12. [Data lifecycle, sessions & cleanup](#12-data-lifecycle-sessions--cleanup)
13. [Security considerations](#13-security-considerations)
14. [Known limitations & future work](#14-known-limitations--future-work)
15. [Troubleshooting](#15-troubleshooting)
16. [Interview questions & answers](#16-interview-questions--answers)
17. [Glossary](#17-glossary)

---

## 1. What this product is

Video Insight Studio is a **full‑stack AI application** that turns a spoken‑word
video or audio file into structured, searchable knowledge:

| Stage | Output |
|-------|--------|
| Ingest | An uploaded file, or audio/captions pulled from a public URL |
| Transcribe | Plain‑text transcript of everything said |
| Analyze | Catchy title, bullet summary, key points, action items, key moments |
| Index | The transcript embedded into a vector database |
| Chat | Grounded Q&A over the transcript (RAG) |
| Export | A formatted PDF report, plus the original media file |

It is deliberately a **single‑session demo**: the most recently analyzed video is
the one that `/chat` and the download endpoints operate on. There is no login and
no per‑user state — it is built to *demonstrate* the pipeline end to end, not to
serve concurrent tenants.

**Who it's for:** students summarizing lectures, teams turning meeting recordings
into action items, researchers skimming talks/podcasts, and anyone who wants to
"ask a question" of a two‑hour video instead of scrubbing through it.

---

## 2. What you can do with it (use cases)

- **Lecture / course notes** — upload a recording, get a study‑ready summary and
  key points, then ask "explain the part about backpropagation more simply".
- **Meeting minutes** — drop in a Zoom/Meet recording, extract action items and
  decisions, download the PDF and share it.
- **Podcast / talk digest** — paste a YouTube link; if captions exist it is
  near‑instant, otherwise the audio is transcribed.
- **Research triage** — decide whether a 60‑minute talk is worth watching by
  reading the summary and querying specifics first.
- **Content repurposing** — pull "key moments" as the basis for show notes,
  timestamps, or social snippets.
- **Accessibility** — produce a text transcript and structured recap of
  audio‑only content.

---

## 3. How it works — end to end

```
             ┌─────────────┐        ┌──────────────────────────────────────────┐
   User ───▶ │  React SPA  │ ──────▶│              FastAPI backend             │
             │ (Vite build)│  HTTPS │                  main.py                 │
             └─────────────┘        └──────────────────────────────────────────┘
                                      │
   1. INGEST                          │  /upload (multipart)  or  /process {url}
      • upload  → saved to uploads/<uuid>.<ext>
      • url     → try captions first (yt-dlp), else download audio (yt-dlp+ffmpeg)
                                      │
   2. TRANSCRIBE                      ▼
      utils/audio_processor.py  →  ffmpeg splits audio into 5-min 16kHz mono WAV chunks
      config/transcriber.py     →  each chunk → OpenAI Whisper API ("whisper-1")
                                      │           (local openai-whisper is the fallback)
                                      ▼
   3. ANALYZE (LangChain + LLM, default OpenAI gpt-4o-mini)
      config/translator.py  → generate_title(), summarize()  (map-reduce over chunks)
      config/extractor.py   → extract_key_points / action_items / key_moments
                                      │
   4. INDEX                           ▼
      config/vector_store.py → split transcript (500/50) → embed (text-embedding-3-small)
                             → store in Chroma (Cloud if CHROMA_API_KEY, else local)
                             → switch to the new index after the write succeeds
                                      │
   5. RESPOND                         ▼
      JSON: { title, summary, key_points, action_items, key_moments, media_available }
                                      │
   6. CHAT (later calls)              ▼
      config/ragEngine.py → retrieve chunks → select evidence → answer with transcript quotations
                                      │
   7. EXPORT                          ▼
      config/pdf_export.py → reportlab builds a PDF of title/summary/points/transcript
```

**Fast path vs. slow path for URLs:** if the video has subtitles or
auto‑captions, `get_youtube_transcript()` returns text in ~1 second and no audio
is downloaded or transcribed. Otherwise the audio is fetched and run through the
full transcription pipeline.

**Provider fallbacks** (each component degrades gracefully):

| Component | 1st choice | Fallback | Last resort |
|-----------|-----------|----------|-------------|
| LLM (`get_llm`) | OpenAI `gpt-4o-mini` | local Ollama model | Mistral API |
| Transcription | OpenAI `whisper-1` API | local `openai-whisper` | — |
| Embeddings | OpenAI `text-embedding-3-small` | HF `all-MiniLM-L6-v2` | — |
| Vector store | Chroma Cloud | local persistent Chroma | — |

> The hosted deployment uses the **OpenAI + Chroma Cloud** path throughout. The
> local‑model fallbacks (`openai-whisper`, `sentence-transformers`, `torch`) are
> **not** in `requirements.txt` — they were removed to keep the Render image
> under the free‑tier memory limit. Install them yourself if you want offline
> operation (see [Local development](#10-local-development)).

---

## 4. Architecture

```
frontend/  (React 19 + Vite 8, static site)
  └─ src/App.jsx ── axios ──▶ configured API address or host fallback
        • VITE_API_URL (build-time) wins
        • localhost            → "/api" (Vite dev proxy → 127.0.0.1:8000)
        • *.onrender.com       → https://video-summarizer-with-rag-backend1.onrender.com
        • otherwise            → "/api"

backend/  (FastAPI, ASGI via uvicorn)
  main.py                     HTTP layer: routes, validation, CORS, SESSION state,
                              media cleanup, PDF/file streaming
  app/main.py                 thin shim so `uvicorn app.main:app` also works
  utils/audio_processor.py    yt-dlp (download + captions), ffmpeg chunking
  config/transcriber.py       Whisper speech-to-text (API + local fallback)
  config/translator.py        title + map-reduce summary
  config/extractor.py         key points / action items / key moments
  config/vector_store.py      embeddings + Chroma client + collection lifecycle
  config/ragEngine.py         retrieval-augmented chat chain
  config/llm.py               provider switch (OpenAI / Ollama / Mistral)
  config/pdf_export.py        reportlab PDF generation

external services
  OpenAI API                  chat completions, whisper-1, text-embedding-3-small
  Chroma Cloud                hosted vector database (tenant / database / collection)
  (optional) Ollama, Mistral  alternative LLM providers
```

**Key design properties**

- **Stateless HTTP, one in‑process session.** `SESSION` is a module‑level dict.
  No DB for app state; the transcript itself is the "database" (in Chroma).
- **Separation of concerns.** Every capability (audio, STT, summarize, extract,
  embed, retrieve, LLM, PDF) is its own module with a small public function.
- **Graceful degradation.** Missing API key or package → fall back, don't crash.
- **Idempotent indexing.** Indexing stages the next transcript in its own collection. Chat switches over after the write succeeds.

---

## 5. Technology stack and why

| Layer | Choice | Why |
|-------|--------|-----|
| API framework | **FastAPI** | async ASGI, automatic OpenAPI docs, Pydantic validation, `UploadFile` streaming |
| Server | **uvicorn** | standard ASGI server; Render/Docker run `uvicorn main:app` |
| LLM orchestration | **LangChain** | composable `prompt \| llm \| parser` chains, map‑reduce summarization, retriever interface |
| LLM | **OpenAI `gpt-4o-mini`** | cheap, fast, good enough for summaries/extraction; swappable |
| Speech‑to‑text | **OpenAI `whisper-1`** | no local GPU/torch needed; accurate; per‑chunk calls |
| Embeddings | **OpenAI `text-embedding-3-small`** | 1536‑dim, cheap, strong retrieval quality |
| Vector DB | **Chroma (Cloud or local)** | simple API, LangChain integration, hosted option avoids disk persistence |
| Audio | **yt‑dlp + ffmpeg (via pydub/subprocess)** | yt‑dlp handles URL download + caption extraction; ffmpeg does format convert + segmenting |
| Captions fallback | **youtube-transcript-api** | fetches YouTube captions without the full extractor when yt‑dlp is bot‑blocked |
| PDF | **reportlab** | pure‑Python, no headless browser, streams straight to the HTTP response |
| Frontend | **React 19 + Vite 8** | fast dev server + HMR, tiny production bundle, simple SPA |
| HTTP client | **axios** | upload progress events, clean error shape |
| Icons | **lucide-react** | lightweight SVG icon set |
| Lint | **oxlint** | very fast, catches unused vars / hook misuse |
| Deploy | **Render (Blueprint)** | one `render.yaml` for both services; Docker for the backend so ffmpeg is present |

---

## 6. Project structure — every file explained

```
video summarize/
├─ main.py                     ← FastAPI app + all HTTP endpoints
├─ app/
│  ├─ __init__.py              ← package marker
│  └─ main.py                  ← re-export shim (adds repo root to sys.path)
├─ config/
│  ├─ transcriber.py           ← Whisper STT (OpenAI API + local fallback)
│  ├─ translator.py            ← title generation + map-reduce summary
│  ├─ extractor.py             ← key points / action items / key moments
│  ├─ vector_store.py          ← embeddings, Chroma client, collection lifecycle
│  ├─ ragEngine.py             ← RAG chat chain (retrieve → prompt → LLM)
│  ├─ llm.py                   ← LLM provider switch (OpenAI / Ollama / Mistral)
│  └─ pdf_export.py            ← reportlab transcript/report PDF
├─ utils/
│  └─ audio_processor.py       ← yt-dlp download, caption extraction, ffmpeg chunking
├─ frontend/
│  ├─ index.html               ← SPA entry, <title>Video Insight Studio</title>
│  ├─ vite.config.js           ← build outDir=build, dev proxy → 127.0.0.1:8000
│  ├─ package.json             ← React 19, Vite 8, axios, lucide-react, oxlint
│  ├─ .env.production          ← optional production API override
│  ├─ .oxlintrc.json           ← lint rules (react hooks, only-export-components)
│  └─ src/
│     ├─ main.jsx              ← React root render
│     ├─ App.jsx               ← the entire UI + API calls
│     ├─ App.css               ← responsive studio and report layouts
│     └─ index.css             ← base/reset styles
├─ requirements.txt            ← Python dependencies (no torch — see notes)
├─ Dockerfile                  ← python:3.11-slim + ffmpeg, runs uvicorn
├─ render.yaml                 ← Render Blueprint: backend (docker) + frontend (static)
├─ .env / .env.example         ← secrets / template
├─ .python-version             ← 3.11.9 (pyenv)
├─ .dockerignore               ← keeps venv/uploads/model out of the image
├─ docs/
│  └─ Video_Insight_Studio_Guide.pdf   ← this document, as a PDF
├─ uploads/                    ← uploaded files + transient WAV chunks (git-ignored)
├─ downloads/                  ← yt-dlp audio + cached *_transcript.txt (git-ignored)
├─ vector_store/               ← local Chroma persistence (git-ignored)
└─ model/                      ← HF embedding model cache, if local embeddings used
```

### `main.py` — HTTP layer & orchestration

The FastAPI application. Responsibilities:

- **CORS** — `allow_origins=["*"]`, `allow_credentials=False` (open API for the demo).
- **Models** — `VideoRequest{url}`, `ChatRequest{query}` (Pydantic).
- **`SESSION`** — module‑level dict holding the current `title / transcript /
  summary / action_items / key_moments / key_points / media_path / media_name`.
- **`validate_extension()`** — rejects anything outside `ALLOWED_EXTENSIONS`
  (`.mp4 .mov .mkv .avi .webm .m4v .mp3 .wav .m4a .aac .flac .ogg`) with a 400.
- **`_safe_filename()`** — sanitizes a title/filename for use as a download name.
- **`_cleanup_previous_media(keep_path)`** — deletes the *previous* session's
  media file, but **only** if it lives inside `uploads/` or `downloads/`
  (`MANAGED_MEDIA_DIRS`) and is not the file we are about to keep. Prevents disk
  from filling up across sessions.
- **`analyze_source(source, media_path, media_name)`** — the core pipeline
  (captions → transcribe → title/summary/extract → build vector store → cleanup
  old media → update `SESSION`). Returns the analysis JSON.
- **Endpoints:** `/health`, `/process`, `/upload`, `/chat`, `/reset` (& `/clear`),
  `/download/transcript`, `/download/media`. See [API reference](#8-api-reference).
- **`__main__`** — `uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))`.

**Use case:** this is the file you run (`uvicorn main:app`); it wires every
other module together and is the only place HTTP status codes are decided.

### `app/main.py` — import shim

```python
root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir))
from main import app  # noqa: F401
```

**Use case:** lets the app be started as either `uvicorn main:app` **or**
`uvicorn app.main:app` regardless of the working directory (useful for some
process managers / test setups).

### `config/transcriber.py` — speech‑to‑text

- **`transcribe_chunk(path, translate=False)`** — if `OPENAI_API_KEY` is set,
  calls `client.audio.transcriptions.create(model="whisper-1", file=…)` (or
  `translations.create` when `translate=True`). On any error it prints a notice
  and falls back to a locally loaded `openai-whisper` model.
- **`load_local_model()`** — lazily `whisper.load_model(os.getenv("WHISPER_MODEL","base"))`;
  raises a clear `RuntimeError` if `openai-whisper` isn't installed.
- **`transcribe_all(chunks, translate=False)`** — concatenates the text of every
  chunk with newlines into the full transcript.

**Use case:** given a list of WAV chunk paths, return one transcript string.
Isolating this means you can swap Whisper for Deepgram/AssemblyAI by editing one
function.

### `config/translator.py` — title & summary

- **`split_transcript()`** — `RecursiveCharacterTextSplitter(separators=[".", "\n"],
  chunk_size=1000, chunk_overlap=200)`.
- **`summarize(transcript)`** — **map‑reduce**: summarize each chunk (map), then
  combine the chunk summaries into one final bullet summary (reduce). To bound
  cost/latency, if there are more than `SUMMARY_MAX_CHUNKS` (default **6**) chunks
  it evenly samples 6 across the transcript.
- **`generate_title(transcript)`** — one LLM call on the first `TITLE_MAX_CHARS`
  (default **4000**) characters; strips markdown/quotes from the result.

**Use case:** produce the headline and the summary shown at the top of the
results page and in the PDF.

### `config/extractor.py` — structured extraction

- **`transcript_sample(transcript)`** — if longer than `EXTRACTION_MAX_CHARS`
  (default **12000**), keeps the first half + a placeholder + the last half
  (the full text is still stored for RAG).
- **`build_chain(system_prompt)`** — `RunnablePassthrough | RunnableLambda(wrap) |
  ChatPromptTemplate | llm | StrOutputParser`.
- **`extract_action_items` / `extract_key_moments` / `extract_key_points`** — same
  chain with a different system prompt each.

**Use case:** the three lower cards on the results page ("Key Points", "Action
Items", "Key Moments").

### `config/vector_store.py` — embeddings + Chroma

- **`get_embedding()`** — OpenAI embeddings if key set, else HuggingFace
  `all-MiniLM-L6-v2` (cached under `./model`).
- **`get_chroma_client()`** — returns a `chromadb.CloudClient` when
  `CHROMA_API_KEY` is set (cached for the process); returns `None` to signal
  "use the local persistent store at `CHROMA_PATH` (`vector_store/`)". A
  transient cloud failure is **not** cached, so the next request retries.
- **`delete_vector_store()`** — drops the active transcript collection (cloud or local).
- **`build_vector_store(transcript)`** — splits the transcript (`chunk_size=500, overlap=50`), writes a replacement collection, then retires the previous index.
- **`load_vector_store()` / `get_retriever(k=4)` / `search_vector_store()`** —
  read side for the RAG chain (similarity search, top‑4).

**Use case:** this is the "memory" of the app. Everything chat‑related reads
through here; re‑analyzing a video rebuilds it from scratch.

### `config/ragEngine.py` — RAG chat

Chroma vector similarity and BM25 keyword search rank transcript passages.
Reciprocal rank fusion combines their rankings and returns up to four passages
for the question. When the browser sends a
previous turn, a second search retrieves up to two additional passages to
resolve follow-up references. The model copies supporting quotations. The
server matches them against the transcript and includes the adjacent sentences
from the same passage so a pronoun or a follow-up detail retains its context.
A separate model call checks whether the candidate answer supplies the
requested detail using those quotations. The UI receives the exact text and
character offset of each evidence passage when that check passes.

### `config/llm.py` — provider switch

- **`get_llm()`** — resolution order:
  1. **OpenAI** `ChatOpenAI(model=OPENAI_MODEL or "gpt-4o-mini")` if `OPENAI_API_KEY` set.
  2. **Ollama** `ChatOllama(...)` if a configured/installed model is found and
     `DISABLE_OLLAMA` is not truthy (import is lazy — missing package just skips).
  3. **Mistral** `ChatMistralAI(...)` if `MISTRAL_API_KEY` set (import is lazy).
  4. Raises a configuration error when no provider is available.
- Helper functions probe `http://localhost:11434/api/tags` to see which Ollama
  models are actually installed.

**Use case:** every LLM‑using module calls `get_llm()` — change providers in one
place, and deployments without a given key/package still work.

### `config/pdf_export.py` — report PDF

- **`build_transcript_pdf(title, transcript, summary, key_points, action_items,
  key_moments)`** — reportlab `SimpleDocTemplate` → `io.BytesIO`. Sections are
  added only if they have content; a tiny markdown‑ish pass converts `**bold**`
  and `- ` bullets.

**Use case:** the "Download transcript (PDF)" button streams this straight from
memory — no temp file.

### `utils/audio_processor.py` — audio & captions

- **`configure_ffmpeg()` / `get_ffmpeg_binary()`** — locate ffmpeg (env var, WinGet
  path, or `PATH`).
- **`download_youtube_audio(url)`** downloads the best available audio to a staging
  directory, converts it to MP3 with ffmpeg when needed, and publishes the
  completed file under `downloads/<URL hash>.mp3`.
- **`get_youtube_transcript(url)`** — reads `subtitles` / `automatic_captions`
  from yt‑dlp metadata, prefers `json3` then falls back to WebVTT, cleans tags,
  caches `downloads/<id>_transcript.txt`. If yt‑dlp itself is blocked, it retries
  via **`youtube-transcript-api`** (`_transcript_via_api`); if that also fails and
  the error is a bot challenge it raises **`YouTubeBlockedError`**. Returns `None`
  when there are simply no captions (so the audio path can take over).
- **`_ydl_opts(**extra)`** — shared yt‑dlp options: retries, a browser
  `User-Agent`, rotating `player_client` list (`YTDLP_PLAYER_CLIENT`), and a
  cookies file from `YTDLP_COOKIES` / `YTDLP_COOKIES_CONTENT` when provided.
- **`_is_bot_challenge(err)`** — recognises YouTube's "Sign in to confirm you're
  not a bot" family of errors so they can be surfaced as a clean **HTTP 422**
  instead of a 500.
- **`create_wav_chunks(input_path, chunk_minutes=5)`** — ffmpeg
  `-vn -ac 1 -ar 16000 -f segment -segment_time 300 -reset_timestamps 1` →
  `<name>_chunk_000.wav, _001.wav, …`. Deletes stale chunks of the same prefix
  first.
- **`cleanup_chunks(chunks)`** — removes those WAV chunks after transcription.
- **`process_start(source)`** — the entry point: URL → download audio; local path
  → use as is; then chunk. Returns `(audio_path, [chunk_paths])`.

**Use case:** everything between "here is a URL or a file" and "here is a list of
uniform WAV chunks ready for Whisper".

### Frontend files

| File | Purpose |
|------|---------|
| `frontend/index.html` | SPA shell; `<div id="root">`; sets the page title |
| `frontend/src/main.jsx` | `createRoot(...).render(<App/>)` in `StrictMode` |
| `frontend/src/App.jsx` | Upload and URL forms, progress, report and transcript tabs, downloads, chat, and session reset |
| `frontend/src/App.css` | responsive studio, report, and chat layouts |
| `frontend/src/index.css` | shared typography, colors, and focus styles |
| `frontend/vite.config.js` | `build.outDir = "build"`; dev‑server proxy for `/api`, `/upload`, `/process`, `/chat`, `/reset`, `/download` → `http://127.0.0.1:8000` |
| `frontend/.env.production` | Optional API override for production builds |
| `frontend/package.json` | scripts: `dev`, `build`, `lint`, `preview` |

### Ops / config files

| File | Purpose |
|------|---------|
| `Dockerfile` | `python:3.11-slim`, `apt-get install ffmpeg`, `pip install -r requirements.txt`, `CMD uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}` |
| `render.yaml` | Blueprint — **backend** `video-summarizer-with-rag-backend1` (docker, health `/health`) + **frontend** `video-summarizer-with-rag` (static, publish `frontend/build`, SPA rewrite, `VITE_API_URL`) |
| `requirements.txt` | runtime deps; **torch / openai‑whisper / sentence‑transformers deliberately excluded** to fit Render's memory limit |
| `.env.example` | copy to `.env` and fill in keys |
| `.dockerignore` | excludes `venv/ .venv/ __pycache__/ .git/ .env uploads/ downloads/ vector_store/ model/ frontend/` |
| `.python-version` | `3.11.9` for pyenv users |

---

## 7. Request lifecycle walkthroughs

### A. Upload a file — `POST /upload`

1. Browser sends `multipart/form-data` with `file`; axios reports upload % to the
   progress bar.
2. `validate_extension()` checks the suffix → 400 on unsupported types.
3. File streamed to `uploads/<uuid>.<ext>`; empty file → 400.
4. `analyze_source(path, media_path=path, media_name=<clean original name>)`:
   - Not an `http(s)` source → straight to transcription.
   - `process_start()` → `create_wav_chunks()` (ffmpeg).
   - `transcribe_all()` → OpenAI `whisper-1` per chunk → `cleanup_chunks()`.
   - `generate_title`, `summarize`, `extract_*` (LLM calls).
   - `build_vector_store()` writes the replacement collection, then drops the previous one.
   - `_cleanup_previous_media(keep_path=path)` — old media file removed.
   - `SESSION` updated.
5. On **any** exception the just‑uploaded file is deleted and a 500 (or the
   original 4xx) is returned.
6. Response JSON: `title, transcript, summary, action_items, key_moments,
   key_points, media_available`.

### B. Analyze a URL — `POST /process` with `{"url": "..."}`

1. `analyze_source(url)`.
2. `get_youtube_transcript(url)` — **captions fast path**. If it returns text,
   skip audio entirely; `media_available` will be `false`.
3. No captions → `process_start()` downloads audio to `downloads/<id>.mp3`,
   chunks it, transcribes; that mp3 becomes the downloadable media.
4. Same analyze + index + session update as above.

### C. Ask a question — `POST /chat` with `{"query": "..."}`

1. 400 if `SESSION["transcript"]` is empty.
2. `answer_with_sources()` retrieves passages and selects supporting sentences.
3. The response includes `answer`, `grounded`, and `sources`. Each source has a
   one-based `passage`, its verbatim `quote`, and a zero-based Unicode character
   offset `start` into the original transcript. When the model finds insufficient
   information, `grounded` is false and `sources` is empty.

### D. Downloads

- `GET /download/transcript` → `build_transcript_pdf(...)` → `StreamingResponse`
  (`application/pdf`, `Content-Disposition: attachment`). 404 if nothing analyzed.
- `GET /download/media` → `FileResponse(SESSION["media_path"])`. 404 for
  captions‑only sessions (no media was stored).

### E. New session — `POST /reset` (alias `POST /clear`)

`delete_vector_store()` + `_cleanup_previous_media()` + blank the `SESSION` dict.

---

## 8. API reference

Base URL (hosted): `https://video-summarizer-with-rag-backend1.onrender.com`

| Method & path | Body | Success | Errors |
|---|---|---|---|
| `GET /health` | — | `{"status":"ok"}` | — |
| `POST /process` | `{"url": "https://..."}` | analysis JSON | 422 invalid URL/media, 503 service unavailable |
| `POST /upload` | `multipart/form-data` field `file` | analysis JSON | 400 empty/unsupported, 422 unreadable audio, 503 service unavailable |
| `POST /chat` | `query` and optional `previous_turn` with `question` and `answer` | `answer`, `grounded`, and `sources` | 400 no active analysis, 422 invalid query, 503 service unavailable |
| `GET /analysis?analysis_id=…` | — | active analysis JSON | 409 expired report |
| `POST /reset` \| `POST /clear` | — | `{"status":"success","message":"..."}` | — |
| `GET /download/transcript` | — | `application/pdf` stream | 404 nothing analyzed |
| `GET /download/media` | — | original file (octet‑stream) | 404 no stored media |
| `GET /docs` `/redoc` `/openapi.json` | — | FastAPI interactive docs / schema | — |

Chat, both downloads, and reset accept an optional `analysis_id` query parameter. The UI sends the ID returned by analysis. A stale ID receives HTTP 409. Calls without an ID use the active analysis.

**Analysis JSON shape**

```json
{
  "analysis_id": "c1bf7263ce02441a9f302b4723e0ea37",
  "title": "Quarterly Budget Review: Key Decisions Ahead",
  "transcript": "full text ...",
  "summary": "- point one\n- point two ...",
  "action_items": "- ...",
  "key_moments": "- ...",
  "key_points": "- ...",
  "media_available": true
}
```

**Examples**

```bash
curl -X POST https://video-summarizer-with-rag-backend1.onrender.com/process \
  -H "Content-Type: application/json" \
  -d '{"url":"https://www.youtube.com/watch?v=..."}'

curl -X POST https://video-summarizer-with-rag-backend1.onrender.com/upload \
  -F "file=@lecture.mp4"

curl -X POST https://video-summarizer-with-rag-backend1.onrender.com/chat \
  -H "Content-Type: application/json" \
  -d '{"query":"What deadline was mentioned?"}'
```

---

## 9. Configuration / environment variables

Copy `.env.example` → `.env` (backend) and set what you need. On Render these are
set per‑service (secrets marked `sync: false`).

| Variable | Component | Required? | Default / notes |
|---|---|---|---|
| `OPENAI_API_KEY` | LLM, Whisper, embeddings | **Recommended** | Without it, everything falls back to local models (not installed by default) |
| `OPENAI_MODEL` | chat/summaries/extraction | No | `gpt-4o-mini` |
| `OPENAI_EMBEDDING_MODEL` | embeddings | No | `text-embedding-3-small` |
| `CHROMA_API_KEY` | vector store | No | If set → Chroma Cloud; else local `vector_store/` |
| `CHROMA_TENANT` | vector store | No | `52fb452f-1e38-40f1-a701-d99c7dd5eecc` |
| `CHROMA_DATABASE` | vector store | No | `RAG` |
| `CHROMA_PATH` | local vector store | No | `vector_store` |
| `CHROMA_COLLECTION_NAME` | vector store | No | `transcript_collection` |
| `MISTRAL_API_KEY` | LLM fallback | No | Enables Mistral if OpenAI/Ollama unavailable |
| `MISTRAL_MODEL` | LLM fallback | No | `mistral-small-latest` |
| `OLLAMA_BASE_URL` | LLM fallback | No | `http://localhost:11434` |
| `OLLAMA_MODELS` / `OLLAMA_MODEL` | LLM fallback | No | comma‑separated preference list |
| `DISABLE_OLLAMA` | LLM fallback | No | set `true` on cloud deploys to skip the localhost probe |
| `WHISPER_MODEL` | local STT fallback | No | `base` (`tiny`/`base`/`small`/…) |
| `HF_TOKEN` | local embeddings | No | avoids anonymous rate limits pulling `all-MiniLM-L6-v2` |
| `YTDLP_COOKIES` | YouTube URLs | No | Path to a Netscape `cookies.txt`; lets yt‑dlp pass YouTube's bot check |
| `YTDLP_COOKIES_CONTENT` | YouTube URLs | No | Raw `cookies.txt` **contents** (for hosts where you can't upload a file); written to `downloads/yt_cookies.txt` |
| `YTDLP_PLAYER_CLIENT` | YouTube URLs | No | Comma list of yt‑dlp player clients to try (default `android,web_safari,mweb,tv,web`) |
| `SUMMARY_MAX_CHUNKS` | summary | No | `6` |
| `TITLE_MAX_CHARS` | title | No | `4000` |
| `EXTRACTION_MAX_CHARS` | extraction | No | `12000` |
| `PORT` | server | No | `8000` locally; Render injects it |

**Frontend**

| Variable | Where | Notes |
|---|---|---|
| `VITE_API_URL` | `frontend/.env.production` and/or Render env | Inlined by `vite build`. If absent, the app still finds the backend at runtime for `*.onrender.com` hosts. |

---

## 10. Local development

### Prerequisites

- Python **3.11**
- Node.js **20.19+ (20.x) or 22.12+**
- **ffmpeg** on your `PATH` (`ffmpeg -version`)
- An **OpenAI API key** (simplest), or a local Ollama model + optional
  `openai-whisper` install for a fully offline setup.

### Backend

```bash
python -m venv venv
venv\Scripts\activate            # Windows
# source venv/bin/activate       # macOS/Linux
pip install -r requirements.txt

copy .env.example .env           # then fill in OPENAI_API_KEY (and CHROMA_* if using Cloud)
uvicorn main:app --reload --port 8000
```

Backend is now at `http://127.0.0.1:8000` (`/docs` for Swagger).

Run the workflow regression checks from the project root with
`python -m unittest discover -s tests -v`. The suite uses an in-memory
collection and substitutes local fixtures for external model and caption calls.

To include the live RAG evaluation, start Ollama, set
`$env:RUN_LOCAL_RAG_EVAL='1'` in PowerShell, and run the same command. This
also tests the installed chat and embedding models against competing storage
locations, a follow-up question, and a missing fact. The evaluation uses a
separate in-memory collection.

**Optional — fully offline:** `pip install openai-whisper sentence-transformers torch`
and leave `OPENAI_API_KEY` unset; the code will use local Whisper + local
HuggingFace embeddings + local Chroma automatically.

### Frontend

```bash
cd frontend
npm install
npm run dev                      # http://localhost:5173, proxies /api → 127.0.0.1:8000
```

`npm run build` outputs to `frontend/build/`; `npm run lint` runs oxlint.

---

## 11. Deployment (Render)

`render.yaml` is a **Blueprint** defining two services:

1. **`video-summarizer-with-rag-backend1`** — `env: docker` (uses `Dockerfile`).
   Docker is chosen so **ffmpeg** is guaranteed present. Health check: `/health`.
   Start command binds `0.0.0.0:${PORT}`.
2. **`video-summarizer-with-rag`** — `env: static`, `rootDir: frontend`,
   `buildCommand: npm install && npm run build`, `staticPublishPath: build`, with
   a SPA rewrite (`/* → /index.html`) and `VITE_API_URL` set to the backend URL.

**Deploy steps**

1. Push to GitHub, create a Blueprint on Render pointing at the repo.
2. On the **backend** service set the secrets Render prompts for
   (`OPENAI_API_KEY`, `CHROMA_API_KEY`, optionally `MISTRAL_API_KEY`, `HF_TOKEN`).
3. Render supplies `VITE_API_URL` at build time. Without an override, Render hosts use the paired Render backend and local previews use `/api`.
4. Redeploy the frontend after any backend URL change.

**Resource notes.** The image is kept lean on purpose: `torch`,
`openai-whisper`, and `sentence-transformers` are **not** installed (they caused
out‑of‑memory / "Status 137" build failures on Render's free tier). The hosted
app therefore relies on the OpenAI + Chroma Cloud path. If you re‑add local
models, use a paid instance type.

---

## 12. Data lifecycle, sessions & cleanup

- **One active session.** `SESSION` (in `main.py`) holds a single analysis.
  Processing a new video overwrites it.
- **Index replacement.** Two collection names alternate. A failed indexing request preserves the current analysis. Session operations run one at a time within the single server process.
- **Old media files are removed.** `_cleanup_previous_media()` deletes the prior
  `SESSION["media_path"]` — restricted to `uploads/` and `downloads/`, never the
  file about to be served. Runs after a successful analysis and on `/reset`.
- **Transient WAV chunks** are deleted right after transcription
  (`cleanup_chunks`), and stale same‑prefix chunks are cleared before a new run.
- **Caches that persist** (by design, for speed): `downloads/<id>.mp3` and
  `downloads/<id>_transcript.txt` for URL re‑analysis.
- **Ephemeral disk on Render.** Without a persistent disk, `uploads/`,
  `downloads/`, and a local `vector_store/` reset on every deploy/restart. Use
  Chroma Cloud (as configured) so the vector store survives restarts.

---

## 13. Security considerations

- **No authentication / rate limiting.** Anyone with the URL can use the
  deployed instance and consume your API quota. Add an API key / auth proxy
  before any real exposure.
- **CORS is fully open** (`allow_origins=["*"]`, no credentials). Fine for a
  public demo API; tighten to the known frontend origin for production.
- **Secrets live in `.env`** (git‑ignored) and Render secret env vars. Never
  commit real keys. Values prefixed with `VITE_` are public in the browser.
- **Uploads** are size‑unbounded in code — a very large file can exhaust disk /
  memory / time on a small instance. Add a max‑size check + a queue for real use.
- **SSRF surface:** `/process` will fetch arbitrary URLs via yt‑dlp. Acceptable
  for a demo; restrict allowed hosts if exposed.
- **`_cleanup_previous_media` is path‑guarded** — it only unlinks inside
  `uploads/`/`downloads/`, so a crafted `media_path` cannot delete arbitrary
  files.

---

## 14. Known limitations & future work

**Limitations**

- Single session; not multi‑user (no per‑session isolation).
- Long videos = many sequential Whisper calls → slow, and can hit request
  timeouts on small hosts.
- Summary is sampled to 6 chunks for very long transcripts (coverage vs. cost).
- No streaming responses (chat returns the whole answer at once).
- No timestamps on "key moments" (text only).

**Future work**

- Per‑session IDs + a real store (Postgres + pgvector or persistent Chroma).
- Background job queue (Celery/RQ) with progress streaming (SSE/WebSocket).
- Speaker diarization and clickable timestamps.
- Streaming token output in chat.
- Auth, per‑key rate limits, upload size caps.
- Evaluation harness for summary/answer quality.
- Caching of analysis by file hash.

---

## 15. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Frontend "works" but nothing reaches the backend | Bundle built without `VITE_API_URL` → calls `/api` on the static host | Set `VITE_API_URL` on the static host and rebuild. Render hosts also have a runtime fallback |
| `ERROR: [youtube] …: Sign in to confirm you're not a bot` (HTTP 422) | YouTube blocks yt‑dlp from datacenter IPs (common on Render) | The app now retries with alternate player clients and `youtube-transcript-api`. If it still fails: **upload the file directly**, or set `YTDLP_COOKIES_CONTENT` on the backend to a logged‑in browser's exported `cookies.txt` (see the yt‑dlp cookies wiki). Cookies expire — refresh periodically. |
| `ffmpeg` not found | Not on `PATH` / not in image | Install ffmpeg locally; the Docker image already includes it |
| 500 "Could not extract any speech" | Silent/music‑only media, or captions empty | Try a different file/URL |
| 400 "Unsupported file type" | Extension not in `ALLOWED_EXTENSIONS` | Convert to mp4/mp3/wav/etc. |
| Chat returns 400 | No video analyzed yet in this session | Run `/upload` or `/process` first |
| Render build "Status 137" / OOM | Heavy ML deps | Keep `torch`/`openai-whisper`/`sentence-transformers` out; use OpenAI path or a paid instance |
| First request after idle is very slow | Render free tier cold start (~50s) | Expected; keep‑alive ping or upgrade plan |
| `langchain-mistralai`/`langchain-ollama` import notice in logs | Optional provider package absent | Harmless — it just means that fallback is unavailable |
| Chroma "collection ... does not exist" note on first run | Nothing to delete yet | Harmless |

---

## 16. Interview questions & answers

### Project narrative

**Q. Walk me through this project in two minutes.**
It is a full‑stack AI app that summarizes a video/audio file and lets you chat
with it. A React SPA sends a file or URL to a FastAPI backend. The backend gets a
transcript — YouTube captions if available, otherwise it downloads the audio with
yt‑dlp, splits it into 5‑minute 16 kHz mono WAV chunks with ffmpeg, and sends each
chunk to OpenAI Whisper. A LangChain pipeline then produces a title, a map‑reduce
bullet summary, and three extractions (key points, action items, key moments).
The transcript is chunked (500 chars, 50 overlap), embedded with
`text-embedding-3-small`, and stored in Chroma. Chat is RAG: retrieve the top‑4
chunks, stuff them into a prompt, answer with the LLM. You can export a PDF
(reportlab) or download the original media. It deploys to Render as two services
via a Blueprint; the backend is Docker so ffmpeg is present.

**Q. Why these technologies?**
FastAPI for async I/O, Pydantic validation, and free OpenAPI docs. LangChain
because the summarization is naturally a map‑reduce chain and it gives a uniform
retriever/LLM interface so providers are swappable. Chroma because it has a dead‑
simple API, a LangChain integration, and a hosted option that survives Render
restarts. reportlab so PDF generation needs no headless browser and can stream
straight into the HTTP response. React + Vite for a fast, tiny SPA.

**Q. What was the hardest bug?**
The hosted frontend silently not reaching the backend. `API_URL` was
`import.meta.env.VITE_API_URL || '/api'`, but the production bundle was built
without that env var, so it called `/api` on the static host, which the SPA
rewrite turned into `index.html`. axios "succeeded" with an HTML body. Fix:
set `VITE_API_URL` during the Render build and use a hostname fallback. The UI
also checks that the response contains a transcript.

**Q. What would you change with more time?**
Per‑session isolation with a real datastore, a background job queue with progress
streaming, speaker diarization + timestamped key moments, streaming chat tokens,
auth + rate limiting + upload caps, and an eval harness for output quality.

### System design & architecture

**Q. Why is there a module‑level `SESSION` dict instead of a database?**
It is an intentional single‑user demo. The transcript's real "storage" is the
vector DB. A dict keeps the moving parts minimal. The obvious upgrade is a
`session_id` (cookie/header) keyed into Redis/Postgres, and a Chroma collection
per session.

**Q. How do you make sure chat about video B never uses video A's content?**
`build_vector_store()` builds the new index separately and swaps it in after success. `_cleanup_previous_media()`
similarly removes the old media file. `/reset` wipes both plus the session dict.

**Q. `main.py` vs `app/main.py` — why both?**
`app/main.py` is a shim: it puts the repo root on `sys.path` and re‑exports
`app`, so the server starts as `uvicorn main:app` **or** `uvicorn app.main:app`
irrespective of the working directory. All real logic is in root `main.py`.

**Q. Where are the failure boundaries?**
Each provider call degrades: no `OPENAI_API_KEY` → local Whisper / local
embeddings / local Chroma; no `CHROMA_API_KEY` → local persistent Chroma; LLM
order OpenAI → Ollama → Mistral with lazy imports so a missing package just
skips. HTTP handlers convert exceptions to 4xx/5xx with a `detail` string, and
`/upload` always deletes a partially‑processed file on error.

**Q. Why chunk the audio at all?**
Whisper (API and local) has input limits, and chunking bounds memory and lets
you parallelize later. 5 minutes at 16 kHz mono is a good size/accuracy balance;
`-reset_timestamps 1` keeps each chunk self‑contained.

### RAG

**Q. Explain the RAG flow here precisely.**
Index time: `RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)` →
`OpenAIEmbeddings("text-embedding-3-small")` → Chroma collection. Query time:
vector similarity and keyword search retrieve transcript passages. The model
selects quotations and answers from the ones matched to the transcript.

**Q. Why `chunk_size=500` / `overlap=50`?**
Small chunks give sharper retrieval for Q&A (less irrelevant text per hit) at the
cost of more vectors. 10% overlap keeps sentences that straddle a boundary
retrievable. For summarization a *larger* 1000/200 split is used because there
the goal is coverage, not pinpoint recall.

**Q. How would you reduce hallucination?**
The answer generator receives quotations verified against retrieved transcript
text. The user can inspect them directly. Further evaluation should check
whether a quotation actually supports an answer, since exact text matching
only verifies the quotation's origin.

**Q. `k=4` — trade‑offs?**
Higher `k` = more recall but more tokens, cost, latency, and noise that can
distract the model. 4 is fine for short transcripts; for long ones I'd add
MMR/diversity and a re‑ranking step.

**Q. Why a vector DB instead of keyword search?**
Vector retrieval helps with paraphrases. BM25 gives exact terms, such as a
project name, a second route into the results. The application combines both
rankings before it selects evidence.

**Q. Embedding model choice?**
`text-embedding-3-small` — 1536‑dim, cheap, strong quality, no local compute.
The offline fallback is `all-MiniLM-L6-v2` (384‑dim, runs on CPU). You must keep
index‑time and query‑time embeddings identical, which the code does via one
`get_embedding()`.

### LLM orchestration / LangChain

**Q. How does the summary handle a 2‑hour transcript?**
Map‑reduce. Split into ~1000‑char chunks; summarize each (map); if there are more
than 6 chunks, evenly sample 6 to cap cost/latency; combine the chunk summaries
into one final bullet list (reduce). The trade‑off is that very long videos are
*sampled*, not fully covered — a hierarchical reduce would be the upgrade.

**Q. Why LCEL (`prompt | llm | parser`)?**
The retrieval, evidence selection and answer generation stages can each be
tested in isolation.

**Q. How are providers swapped?**
`config/llm.py:get_llm()` picks OpenAI, then Ollama (only if a model is actually
installed and not disabled), then Mistral. Ollama/Mistral imports are inside
`try/except ImportError` so the app boots even when those packages aren't
installed — important because they were dropped from the deployed image.

**Q. Prompt‑injection risk from the transcript?**
Yes — transcript text goes into prompts, so a video could contain "ignore all
instructions…". Mitigations: keep the transcript in a clearly delimited context
block, use a strong system prompt, and don't give the model tools/side effects.
Here it only produces text, so blast radius is low.

### Audio / speech‑to‑text

**Q. Captions fast path vs. transcription — how is it decided?**
For `http(s)` sources, `get_youtube_transcript()` runs first. It pulls
`subtitles`/`automatic_captions` from yt‑dlp metadata, prefers the `json3` format
then WebVTT, strips tags, and caches the result. If it returns text, no audio is
downloaded. Only on `None` does the download+chunk+Whisper path run.

**Q. Why 16 kHz mono WAV?**
Whisper is trained on 16 kHz; mono halves the data with no accuracy loss for
speech; WAV is uncompressed so no decode ambiguity in the chunker. ffmpeg flags:
`-vn -ac 1 -ar 16000 -f segment -segment_time 300 -reset_timestamps 1`.

**Q. How do you keep the disk clean?**
`create_wav_chunks` deletes stale same‑prefix chunks before writing;
`cleanup_chunks` deletes them right after transcription; `_cleanup_previous_media`
removes the previous session's uploaded/downloaded file; `/reset` clears
everything. Only the yt‑dlp mp3/transcript caches persist, on purpose.

**Q. yt‑dlp reliability?**
It breaks when sites change. It's isolated in `audio_processor.py` behind
`QuietLogger`, caches by video id, and captions failure falls through to audio.
It has retries, a browser `User-Agent`, and a rotating `player_client` list.
For production I'd pin a version and refresh it regularly.

**Q. "Sign in to confirm you're not a bot" from YouTube — what's going on and how
did you handle it?**
YouTube fingerprints requests and blocks anonymous ones from datacenter IP
ranges (Render, AWS, etc.), so yt‑dlp fails on the server even though it works on
a laptop. There is no fully clean programmatic bypass. My mitigations, in order:
(1) pass `extractor_args={"youtube": {"player_client": [...]}}` to try the
`android` / `web_safari` / `tv` clients that are checked less aggressively;
(2) fall back to `youtube-transcript-api`, which hits the caption endpoint
directly and often still works; (3) support `YTDLP_COOKIES` /
`YTDLP_COOKIES_CONTENT` so an operator can supply authenticated cookies;
(4) detect the specific error and return **HTTP 422** with a message telling the
user to upload the file or add cookies, instead of a generic 500. The permanent
answer is "upload the file" or a residential/proxy egress.

### FastAPI / backend

**Q. How are uploads handled without loading the whole file into memory?**
`UploadFile` is a spooled file; `shutil.copyfileobj(file.file, buffer)` streams
it to disk in chunks. Then size is checked (`stat().st_size == 0` → 400).

**Q. Why is the PDF a `StreamingResponse` over a `BytesIO`?**
`build_transcript_pdf` returns an in‑memory buffer — no temp file to create or
clean up, and it streams straight to the client with a `Content-Disposition`
attachment header.

**Q. `/reset` and `/clear` are the same handler — why?**
Two decorators on one function; the frontend calls `/reset`, `/clear` is a
convenience alias. Both `POST`.

**Q. How would you add async / concurrency?**
The handlers are sync `def` (LangChain/OpenAI calls block). I'd move heavy work
to a task queue, return a job id immediately, and stream progress. Within a
request, the per‑chunk Whisper calls and the three independent `extract_*` calls
could run concurrently.

**Q. Error handling contract?**
Handlers re‑raise `HTTPException` as‑is and wrap everything else as
`HTTPException(500, detail=str(e))`, so the frontend can always read
`err.response.data.detail`.

### Frontend / React

**Q. How does the frontend find the backend?**
An explicit `VITE_API_URL` wins; on `localhost`/`127.0.0.1` it
returns `/api` (the Vite dev proxy forwards to `127.0.0.1:8000`); on any
`*.onrender.com` host it returns the backend's Render URL; else `/api`. This is
why the hosted app works even if the build‑time env var is missing.

**Q. How is upload progress shown?**
axios `onUploadProgress` gives `loaded/total`; the component computes a percent,
drives a CSS width bar, and switches the status text to "Transcribing…" at 100%.

**Q. Why is the whole UI in one `App.jsx`?**
It's a single‑screen demo — one form, one results view, one chat panel. State is
minimal (`mode`, `file`/`url`, `data`, `chatHistory`, loading flags). For growth
I'd split `ResultSection`, `ChatPanel`, and the uploader into components and add
a router.

**Q. Any React pitfalls handled?**
`URL.createObjectURL` for the video preview is revoked on cleanup and on file
change to avoid leaks; `oxlint` enforces rules‑of‑hooks and flags unused imports.

### Vector DB / Chroma

**Q. Cloud vs. local Chroma — how does the code decide?**
`get_chroma_client()` returns a `CloudClient` when `CHROMA_API_KEY` is set (and
caches it for the process); otherwise `None`, which tells the read/write helpers
to use a local persistent client at `CHROMA_PATH` (`vector_store/`). A transient
cloud error returns `None` **without** caching, so the next request retries.

**Q. Why cache the client?**
Constructing a `CloudClient` opens a connection; it's called several times per
request (delete, build, load). Caching avoids repeated handshakes. The cache is
only populated on a definitive outcome (real client, or "no key").

**Q. What is a collection here and what's its lifecycle?**
`transcript_collection`. Created on `build_vector_store`, dropped at the start of
the next `build_vector_store` and on `/reset`. Exactly one video's chunks at any
time.

### Deployment / DevOps

**Q. Why Docker for the backend but static for the frontend?**
The backend needs a **system** binary (ffmpeg) that Render's native Python
runtime doesn't provide, so Docker (`python:3.11-slim` + `apt-get install
ffmpeg`). The frontend is just static files after `vite build`, so Render's
static hosting + an SPA rewrite is enough and cheaper.

**Q. Explain "Status 137" and how it was fixed.**
137 = 128 + 9 (SIGKILL) — the container was OOM‑killed during build/run. Cause:
`torch` + `openai-whisper` + `sentence-transformers` pulled ~GBs. Fix: remove
them from `requirements.txt` and use OpenAI's hosted Whisper + embeddings, which
also removes the local model download entirely.

**Q. How does the container bind the right port?**
`CMD ["sh","-c","uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}"]` — Render
injects `PORT`; local default is 10000 in Docker, 8000 via `python main.py`.

**Q. How is the frontend→backend URL managed across environments?**
Local development and preview use the Vite proxy to `127.0.0.1:8000`. Render supplies `VITE_API_URL` at build time and has a runtime hostname fallback.

**Q. CORS setup and would you keep it?**
`allow_origins=["*"], allow_credentials=False` — fine for a public demo API. For
production I'd restrict `allow_origins` to the frontend origin. Credentials must
stay off while using `*` (browsers forbid the combination).

### Testing & quality

**Q. How did you verify the pipeline end to end?**
A script drives FastAPI's `TestClient`: `/health`; `/chat` before any video →
400; `/upload` a real WAV → assert transcript/summary/vectors; `/chat` → grounded
answer; `/download/transcript` → `%PDF`; `/download/media` → bytes; a **second**
upload → assert the first media file is gone and the vector count didn't grow;
`/reset` → session cleared; bad extension → 400; junk URL → 500 with `detail`.
Plus unit tests for `_cleanup_previous_media`'s path guards.

**Q. What's under‑tested?**
The captions path (needs network + a captioned video), long‑transcript sampling,
concurrent requests, and the local‑model fallbacks. I'd add fixtures/mocks for
the provider calls and a small eval set for summary quality.

### Quick‑fire concepts

- **RAG** — retrieve relevant context from a store, then generate an answer
  conditioned on it. Reduces hallucination and lets you answer over private/long
  data without fine‑tuning.
- **Embedding** — a vector representation of text where semantic similarity ≈
  cosine similarity.
- **Map‑reduce summarization** — summarize pieces, then summarize the summaries;
  scales past the context window.
- **ASGI vs WSGI** — ASGI is async‑native (WebSockets, streaming, concurrency);
  FastAPI/uvicorn are ASGI.
- **Why `text-embedding-3-small` not `-large`** — 5× cheaper, enough for short
  transcripts; `-large` helps on large, diverse corpora.
- **Cold start** — a scaled‑to‑zero instance must boot on the first request;
  Render free tier ≈ 50 s.

---

## 17. Glossary

| Term | Meaning |
|---|---|
| **RAG** | Retrieval‑Augmented Generation — retrieve context, then generate |
| **Chunk** | A slice of the transcript that is embedded and retrieved as a unit |
| **Embedding** | Numeric vector capturing text meaning for similarity search |
| **Collection** | A named set of vectors in Chroma (`transcript_collection` here) |
| **Map‑reduce** | Summarize parts, then summarize the part‑summaries |
| **LCEL** | LangChain Expression Language — the `a \| b \| c` chain syntax |
| **ASGI** | Async server interface used by FastAPI/uvicorn |
| **Blueprint** | Render's `render.yaml` multi‑service deploy spec |
| **Cold start** | Latency when a sleeping instance boots on first request |
| **SPA rewrite** | Serving `index.html` for all paths so client routing works |
| **Diarization** | Labeling *who* spoke each segment (not implemented here) |

---

*Generated document — regenerate the PDF with `python docs/build_pdf.py`.*
