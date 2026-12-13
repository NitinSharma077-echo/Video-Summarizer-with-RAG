import yt_dlp
from pydub import AudioSegment
from typing import Optional
import os
from hashlib import sha256
from html import unescape
import json
import re
import subprocess
from tempfile import TemporaryDirectory
import time
import urllib.request
from urllib.parse import urlparse
download_audio='downloads'
os.makedirs(download_audio,exist_ok=True)


def configure_ffmpeg():
    local_app_data = os.getenv("LOCALAPPDATA")
    candidate_paths = [
        os.getenv("FFMPEG_BINARY"),
        os.path.join(local_app_data, "Microsoft", "WinGet", "Links", "ffmpeg.exe") if local_app_data else None,
    ]
    for path in candidate_paths:
        if path and os.path.exists(path):
            AudioSegment.converter = path
            AudioSegment.ffmpeg = path
            return


configure_ffmpeg()


def get_ffmpeg_binary() -> str:
    if AudioSegment.converter and os.path.exists(AudioSegment.converter):
        return AudioSegment.converter
    return os.getenv("FFMPEG_BINARY", "ffmpeg")


class QuietLogger:
    def debug(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


class YouTubeBlockedError(RuntimeError):
    """YouTube refused automated access (bot check / login wall)."""


class MediaInputError(ValueError):
    """The supplied recording could not be read."""


YT_BLOCKED_MESSAGE = (
    "YouTube is blocking automated access from this server ('Sign in to confirm "
    "you're not a bot'). Download the video and upload the file directly, use a "
    "non-YouTube URL, or configure YouTube cookies on the backend via the "
    "YTDLP_COOKIES (file path) or YTDLP_COOKIES_CONTENT (cookies.txt contents) "
    "environment variable."
)

_BOT_MARKERS = (
    "sign in to confirm",
    "not a bot",
    "confirm you’re not a bot",
    "this content isn’t available",
    "login required",
    "account cookies",
)


def _is_bot_challenge(err) -> bool:
    return any(marker in str(err).lower() for marker in _BOT_MARKERS)


def _cookiefile() -> Optional[str]:
    """A cookies.txt path from env, if the operator supplied one."""
    path = (os.getenv("YTDLP_COOKIES") or "").strip()
    if path and os.path.exists(path):
        return path
    content = os.getenv("YTDLP_COOKIES_CONTENT")
    if content and content.strip():
        cached = os.path.join(download_audio, "yt_cookies.txt")
        try:
            if not os.path.exists(cached) or os.path.getsize(cached) != len(content):
                with open(cached, "w", encoding="utf-8") as handle:
                    handle.write(content)
        except OSError:
            return None
        return cached
    return None


def _player_clients() -> list:
    raw = os.getenv("YTDLP_PLAYER_CLIENT", "android,web_safari,mweb,tv,web")
    return [c.strip() for c in raw.split(",") if c.strip()]


def _ydl_opts(**extra) -> dict:
    """Common yt-dlp options: quiet, retries, alternate player clients, cookies."""
    opts = {
        "noplaylist": True,
        "playlistend": 1,
        "quiet": True,
        "noprogress": True,
        "no_warnings": True,
        "logger": QuietLogger(),
        "retries": 3,
        "extractor_retries": 3,
        "socket_timeout": 30,
        "extractor_args": {"youtube": {"player_client": _player_clients()}},
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
        },
    }
    cookiefile = _cookiefile()
    if cookiefile:
        opts["cookiefile"] = cookiefile
    opts.update(extra)
    return opts


def _video_id(url: str) -> Optional[str]:
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host in {"youtu.be"}:
        return parsed.path.lstrip("/").split("/")[0] or None
    if host == "youtube.com" or host.endswith(".youtube.com"):
        if parsed.path.startswith(("/shorts/", "/embed/", "/live/")):
            return parsed.path.split("/")[2] or None
        for pair in parsed.query.split("&"):
            if pair.startswith("v="):
                return pair[2:] or None
    return None


def _transcript_via_api(url: str) -> Optional[str]:
    """Fallback caption fetch that doesn't go through the full yt-dlp extractor.

    Works with both youtube-transcript-api v1.x (``YouTubeTranscriptApi().fetch``)
    and the older ``YouTubeTranscriptApi.get_transcript`` classmethod.
    """
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        return None
    video_id = _video_id(url)
    if not video_id:
        return None

    langs = ["en", "en-US", "en-GB"]
    attempts = []
    try:
        api = YouTubeTranscriptApi()
        if hasattr(api, "fetch"):
            attempts.append(lambda: api.fetch(video_id, languages=langs))
            attempts.append(lambda: api.fetch(video_id))
    except Exception:
        pass
    if hasattr(YouTubeTranscriptApi, "get_transcript"):
        attempts.append(lambda: YouTubeTranscriptApi.get_transcript(video_id, languages=langs))
        attempts.append(lambda: YouTubeTranscriptApi.get_transcript(video_id))

    for attempt in attempts:
        try:
            result = attempt()
        except Exception:
            continue
        parts = []
        for segment in result:
            text = getattr(segment, "text", None)
            if text is None and isinstance(segment, dict):
                text = segment.get("text", "")
            if text and text.strip():
                parts.append(text.strip())
        joined = "\n".join(parts).strip()
        if joined:
            return joined
    return None


def download_youtube_audio(url: str) -> str:
    media_id = sha256(url.encode()).hexdigest()
    cached_mp3 = os.path.join(download_audio, f"{media_id}.mp3")
    if os.path.isfile(cached_mp3) and os.path.getsize(cached_mp3) > 0:
        return cached_mp3
    try:
        # Only publish the cache entry after conversion completes. Keeping
        # intermediate files here lets Windows release them before cleanup.
        with TemporaryDirectory(dir=download_audio, prefix=".media-", ignore_cleanup_errors=True) as staging:
            ydl_opts = _ydl_opts(
                format="bestaudio/best",
                outtmpl=os.path.join(staging, "source.%(ext)s"),
                windowsfilenames=True,
                ignoreerrors=False,
            )
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                downloaded = ydl.prepare_filename(info)
            if not os.path.isfile(downloaded):
                raise MediaInputError("The link did not provide a downloadable audio track.")
            encoded = downloaded
            if not downloaded.lower().endswith(".mp3"):
                encoded = os.path.join(staging, "audio.mp3")
                conversion = subprocess.run([
                    get_ffmpeg_binary(), "-nostdin", "-loglevel", "error", "-y",
                    "-i", downloaded, "-map", "0:a:0", "-vn", "-c:a", "libmp3lame", "-b:a", "192k", encoded,
                ], capture_output=True)
                if conversion.returncode:
                    raise MediaInputError("Could not decode an audio track from this link.")
            if not os.path.isfile(encoded) or os.path.getsize(encoded) == 0:
                raise MediaInputError("The link did not provide a downloadable audio track.")
            for attempt in range(6):
                try:
                    os.replace(encoded, cached_mp3)
                    break
                except PermissionError as exc:
                    if getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == 5:
                        raise
                    time.sleep(0.1 * 2 ** attempt)
            return cached_mp3
    except Exception as e:
        if _is_bot_challenge(e):
            raise YouTubeBlockedError(YT_BLOCKED_MESSAGE) from e
        if isinstance(e, yt_dlp.utils.DownloadError):
            raise MediaInputError("Could not read this video URL. Check the link or upload the recording directly.") from e
        raise


def _subtitle_candidates(info: dict):
    preferred_languages = ("en", "en-US", "en-GB")
    subtitle_groups = (info.get("subtitles") or {}, info.get("automatic_captions") or {})

    languages = dict.fromkeys((*preferred_languages, *(lang for group in subtitle_groups for lang in group)))
    for language in languages:
        for group in subtitle_groups:
            for ext in ("json3", "vtt"):
                yield from (track for track in group.get(language, []) if track.get("ext") == ext)


def _download_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


def _json3_to_text(raw_text: str) -> str:
    payload = json.loads(raw_text)
    lines = []
    for event in payload.get("events", []):
        text = "".join(segment.get("utf8", "") for segment in event.get("segs", []))
        text = " ".join(text.split())
        if text:
            lines.append(text)
    return "\n".join(lines)


def _vtt_to_text(raw_text: str) -> str:
    lines = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if (
            not stripped
            or stripped == "WEBVTT"
            or "-->" in stripped
            or stripped.startswith(("Kind:", "Language:", "NOTE"))
            or re.fullmatch(r"\d+", stripped)
        ):
            continue
        cleaned = re.sub(r"<[^>]+>", "", stripped)
        cleaned = " ".join(cleaned.split())
        cleaned = unescape(cleaned)
        if cleaned and (not lines or cleaned != lines[-1]):
            lines.append(cleaned)
    return "\n".join(lines)


def get_youtube_transcript(url: str) -> Optional[str]:
    info = None
    try:
        with yt_dlp.YoutubeDL(_ydl_opts()) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        # yt-dlp couldn't even read the metadata (often the bot wall). Try the
        # lighter caption API before giving up so the audio path can take over.
        api_text = _transcript_via_api(url)
        if api_text:
            return api_text
        if _is_bot_challenge(e):
            raise YouTubeBlockedError(YT_BLOCKED_MESSAGE) from e
        return None

    if not info or info.get("_type") in {"playlist", "multi_video"}:
        raise MediaInputError("Paste a link to one recording instead of a playlist.")
    video_id = _video_id(url)
    cache_id = video_id if video_id and re.fullmatch(r"[\w-]{11}", video_id) else sha256(url.encode()).hexdigest()
    transcript_path = os.path.join(download_audio, f"{cache_id}_transcript.txt")
    if os.path.exists(transcript_path):
        with open(transcript_path, "r", encoding="utf-8") as handle:
            cached_transcript = handle.read().strip()
        if cached_transcript:
            return cached_transcript

    for candidate in _subtitle_candidates(info):
        subtitle_url = candidate.get("url")
        if not subtitle_url:
            continue
        try:
            raw_text = _download_text(subtitle_url)
            if candidate.get("ext") == "json3":
                transcript = _json3_to_text(raw_text)
            elif raw_text.lstrip("\ufeff \r\n").startswith("WEBVTT"):
                transcript = _vtt_to_text(raw_text.lstrip("\ufeff"))
            else:
                continue
        except Exception:
            continue
        transcript = transcript.strip()
        if transcript:
            with open(transcript_path, "w", encoding="utf-8") as handle:
                handle.write(transcript)
            return transcript

    # No usable captions from yt-dlp metadata — last try via the caption API.
    return _transcript_via_api(url)


def convert_to_wave(input_path:str):
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Video or audio file not found: {input_path}")
    output_path=os.path.splitext(input_path)[0]+"_converted.wav"
    audio=AudioSegment.from_file(input_path)
    audio=audio.set_channels(1).set_frame_rate(16000)
    audio.export(output_path,format="wav")
    return output_path

def chunk_audio(wav_path,chunk_minutes=5):
    audio=AudioSegment.from_file(wav_path)
    chunk_duration_ms=chunk_minutes*60*1000
    chunks=[]
    for i,start in enumerate(range(0,len(audio),chunk_duration_ms)):
        chunk=audio[start:start+chunk_duration_ms]
        chunk_path=f"{wav_path}_chunk_{i}.wav"
        chunk.export(chunk_path,format="wav")
        chunks.append(chunk_path)
    return chunks


def create_wav_chunks(input_path: str, chunk_minutes: int = 5):
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Video or audio file not found: {input_path}")

    chunk_pattern = os.path.splitext(input_path)[0] + "_chunk_%03d.wav"
    chunk_dir = os.path.dirname(input_path) or "."
    chunk_prefix = os.path.splitext(os.path.basename(input_path))[0] + "_chunk_"
    for filename in os.listdir(chunk_dir):
        if filename.startswith(chunk_prefix) and filename.endswith(".wav"):
            os.remove(os.path.join(chunk_dir, filename))

    command = [
        get_ffmpeg_binary(),
        "-y",
        "-i", input_path,
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-f", "segment",
        "-segment_time", str(chunk_minutes * 60),
        "-reset_timestamps", "1",
        chunk_pattern,
    ]
    completed = subprocess.run(command, capture_output=True)

    chunks = [
        os.path.join(chunk_dir, filename)
        for filename in sorted(os.listdir(chunk_dir))
        if filename.startswith(chunk_prefix) and filename.endswith(".wav")
    ]
    if completed.returncode != 0 or not chunks:
        cleanup_chunks(chunks)
        raise MediaInputError("Could not decode an audio track. Choose a playable recording with speech.")
    return chunks
    
def cleanup_chunks(chunks):
    """Remove the temporary wav chunks written for transcription."""
    for chunk_path in chunks or []:
        try:
            os.remove(chunk_path)
        except OSError:
            pass


def process_start(source: str):
    parsed_source = urlparse(source)
    if parsed_source.scheme in {"http", "https"}:
        audio_path = download_youtube_audio(source)
    else:
        audio_path = source
    return audio_path, create_wav_chunks(audio_path)
    
