from asyncio import Lock
from fastapi import APIRouter, Depends, FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, HttpUrl, StringConstraints
import logging
import os
import re
import shutil
import traceback
from pathlib import Path
from uuid import uuid4
from typing import Annotated, Iterable
from urllib.parse import quote, urlparse
from config.transcriber import transcribe_all
from utils.audio_processor import (
    MediaInputError,
    YouTubeBlockedError,
    cleanup_chunks,
    get_youtube_transcript,
    process_start,
)
from config.translator import summarize, generate_title
from config.extractor import extract_action_items, extract_key_moments, extract_key_points
from config.vector_store import build_vector_store, delete_vector_store
from config.ragEngine import answer_with_sources
from config.pdf_export import build_transcript_pdf
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Video Insight Studio")
api = APIRouter()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@api.get("/health")
def health():
    return {"status": "ok"}

class VideoRequest(BaseModel):
    url: HttpUrl

class PreviousTurn(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class ChatRequest(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    previous_turn: PreviousTurn | None = None

class TranscriptEvidence(BaseModel):
    passage: int
    quote: str
    start: int | None


class ChatResponse(BaseModel):
    answer: str
    grounded: bool
    sources: list[TranscriptEvidence]

UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)
DOWNLOAD_DIR = Path("downloads")
# Directories whose media files we own and may delete when a new video arrives.
MANAGED_MEDIA_DIRS = (UPLOAD_DIR.resolve(), DOWNLOAD_DIR.resolve())
ALLOWED_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v",
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg",
}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}

# Single active-session state: this is a single-tenant demo app, so the most
# recently analyzed video/audio is what /chat, /download/transcript and
# /download/media operate on.
SESSION = {
    "analysis_id": None,
    "title": "",
    "transcript": "",
    "summary": "",
    "action_items": "",
    "key_moments": "",
    "key_points": "",
    "media_path": None,
    "media_name": None,
}

session_lock = Lock()


async def active_session(analysis_id: str | None = None):
    # Keep the media file and index alive through the entire response, including downloads.
    async with session_lock:
        if analysis_id is not None and analysis_id != SESSION["analysis_id"]:
            raise HTTPException(409, "This analysis has ended. Start a new session to analyze another recording.")
        yield


def service_error(exc: Exception, detail: str):
    # Provider errors can include credentials or request payloads.
    last = traceback.extract_tb(exc.__traceback__)[-1]
    logging.getLogger(__name__).error("%s (%s in %s:%s)", detail, type(exc).__name__, Path(last.filename).name, last.lineno)
    return HTTPException(status_code=503, detail=detail)


def validate_extension(filename: str, allowed_extensions: Iterable[str] = ALLOWED_EXTENSIONS) -> str:
    suffix = Path(filename or "").suffix.lower()
    if not suffix:
        raise HTTPException(status_code=400, detail="Uploaded file must have a video or audio extension.")
    if suffix not in allowed_extensions:
        allowed = ", ".join(sorted(allowed_extensions))
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{suffix}'. Use one of: {allowed}")
    return suffix


def _safe_filename(name: str) -> str:
    name = re.sub(r"[^\w\-. ]", "_", name or "video").strip() or "video"
    return name[:120]


def _cleanup_previous_media(keep_path: str = None):
    """Delete the previous session's downloaded/uploaded media file.

    Called whenever a new video/audio is analyzed so old files don't pile up on
    disk between sessions. Only touches files inside our own uploads/downloads
    directories, and never the file we're about to keep.
    """
    old_path = SESSION.get("media_path")
    if not old_path:
        return
    try:
        resolved = Path(old_path).resolve()
        keep = Path(keep_path).resolve() if keep_path else None
    except (OSError, RuntimeError, ValueError):
        return
    if keep is not None and resolved == keep:
        return
    for base in MANAGED_MEDIA_DIRS:
        try:
            if resolved == base or base in resolved.parents:
                resolved.unlink(missing_ok=True)
                return
        except (OSError, ValueError):
            continue


def analyze_source(source: str, media_path: str = None, media_name: str = None):
    parsed_source = urlparse(source)
    transcript = None
    if parsed_source.scheme in {"http", "https"}:
        transcript = get_youtube_transcript(source)

    if not transcript:
        audio_path, chunks = process_start(source)
        try:
            transcript = transcribe_all(chunks)
        finally:
            cleanup_chunks(chunks)
        # process_start() downloads YouTube audio to disk when captions are
        # unavailable, so that file becomes the downloadable media too.
        if media_path is None and parsed_source.scheme in {"http", "https"} and os.path.exists(audio_path):
            media_path = audio_path

    if not transcript or not transcript.strip():
        raise MediaInputError("Could not extract any speech from this source. Try a different file or URL.")

    title = generate_title(transcript)
    summary = summarize(transcript)
    action_items = extract_action_items(transcript)
    key_moments = extract_key_moments(transcript)
    key_points = extract_key_points(transcript)

    build_vector_store(transcript)

    # New video indexed successfully -> drop the previous session's media file.
    _cleanup_previous_media(keep_path=media_path)

    SESSION.update(
        analysis_id=uuid4().hex,
        title=title,
        transcript=transcript,
        summary=summary,
        action_items=action_items,
        key_moments=key_moments,
        key_points=key_points,
        media_path=media_path,
        media_name=media_name or (os.path.basename(media_path) if media_path else None),
    )

    return analysis_result()


def analysis_result():
    fields = ("analysis_id", "title", "transcript", "summary", "action_items", "key_moments", "key_points")
    result = {key: SESSION[key] for key in fields}
    result["media_available"] = bool(SESSION["media_path"] and os.path.isfile(SESSION["media_path"]))
    return result


@api.get("/analysis", dependencies=[Depends(active_session)])
def read_analysis(analysis_id: str):
    return analysis_result()

@api.post("/process", dependencies=[Depends(active_session)])
def process_video(request: VideoRequest):
    try:
        return analyze_source(str(request.url))
    except HTTPException:
        raise
    except (MediaInputError, YouTubeBlockedError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except Exception as e:
        raise service_error(e, "Could not complete the analysis. Check the transcription, model and index services, then retry.") from e


@api.post("/upload", dependencies=[Depends(active_session)])
def upload_video(file: UploadFile = File(...)):
    suffix = validate_extension(file.filename or "")
    upload_path = (UPLOAD_DIR / f"{uuid4().hex}{suffix}").resolve()
    try:
        with upload_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        if upload_path.stat().st_size == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        return analyze_source(
            str(upload_path),
            media_path=str(upload_path),
            media_name=_safe_filename(file.filename or upload_path.name),
        )
    except HTTPException:
        upload_path.unlink(missing_ok=True)
        raise
    except MediaInputError as e:
        upload_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(e)) from e
    except Exception as e:
        upload_path.unlink(missing_ok=True)
        raise service_error(e, "Could not complete the analysis. Check the transcription, model and index services, then retry.") from e

@api.post("/chat", dependencies=[Depends(active_session)], response_model=ChatResponse)
def chat(request: ChatRequest):
    if not SESSION["transcript"]:
        raise HTTPException(status_code=400, detail="Process a video or audio file first.")
    try:
        previous = request.previous_turn.model_dump() if request.previous_turn else None
        return answer_with_sources(request.query, previous)
    except Exception as e:
        raise service_error(e, "Transcript chat is unavailable. Check the model and index services, then retry.") from e


@api.post("/reset", dependencies=[Depends(active_session)])
@api.post("/clear", dependencies=[Depends(active_session)])
def reset_session():
    try:
        delete_vector_store()
    except Exception as e:
        raise service_error(e, "Could not clear the transcript index. Please retry.") from e
    _cleanup_previous_media()
    SESSION.update(
        analysis_id=None,
        title="",
        transcript="",
        summary="",
        action_items="",
        key_moments="",
        key_points="",
        media_path=None,
        media_name=None,
    )
    return {"status": "success", "message": "Conversation and vector database cleared for new session."}



@api.get("/download/transcript", dependencies=[Depends(active_session)])
def download_transcript():
    if not SESSION["transcript"]:
        raise HTTPException(status_code=404, detail="No transcript available yet. Process a video first.")

    buffer = build_transcript_pdf(
        title=SESSION["title"],
        transcript=SESSION["transcript"],
        summary=SESSION["summary"],
        key_points=SESSION["key_points"],
        action_items=SESSION["action_items"],
        key_moments=SESSION["key_moments"],
    )
    filename = f"{_safe_filename(SESSION['title'] or 'transcript')}.pdf"
    return StreamingResponse(
        buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@api.get("/download/media", dependencies=[Depends(active_session)])
def download_media():
    media_path = SESSION["media_path"]
    if not media_path or not os.path.exists(media_path):
        raise HTTPException(
            status_code=404,
            detail="No downloadable video/audio for this session (captions-only URL analysis doesn't store media).",
        )
    filename = SESSION["media_name"] or os.path.basename(media_path)
    return FileResponse(media_path, filename=filename, media_type="application/octet-stream")


app.include_router(api)
app.include_router(api, prefix="/api", include_in_schema=False)
frontend_build = Path(__file__).resolve().parent / "frontend" / "build"
if (frontend_build / "index.html").is_file():
    app.mount("/", StaticFiles(directory=frontend_build, html=True), name="studio")


if __name__ == "__main__":
    import argparse
    import uvicorn
    parser = argparse.ArgumentParser(description="Run Video Insight Studio")
    parser.add_argument("--local", action="store_true", help="Use local Whisper, Ollama, embeddings and Chroma on loopback")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    args = parser.parse_args()
    if args.local:
        os.environ["STUDIO_LOCAL_ONLY"] = "1"
        os.environ["DISABLE_OLLAMA"] = "false"
    uvicorn.run(app, host="127.0.0.1" if args.local else "0.0.0.0", port=args.port)
