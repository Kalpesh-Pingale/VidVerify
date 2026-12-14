"""Video Analysis & Validation — FastAPI backend.

Serves a single-page UI and exposes two endpoints:
  POST /api/analyze  — upload one or more videos, get structured analysis JSON
  POST /api/ask      — ask a free-form question about already-analyzed videos

Uploaded videos are registered in-memory (video_id -> Gemini file handle) so
follow-up questions don't need a re-upload. Gemini's Files API keeps files for
~48h; restart the server to clear the registry.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Load .env from the project root (one level above backend/), regardless of cwd.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from analyzer import (  # noqa: E402  (after load_dotenv so the key is read)
    VideoAnalyzer,
    configured_default_model,
    is_allowed_model,
    list_available_models,
)
from mediaprobe import analyze_media  # noqa: E402  — deterministic ffprobe technical checks

STATIC_DIR = Path(__file__).resolve().parent / "static"

ALLOWED_EXT = {
    ".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v",
    ".mpeg", ".mpg", ".3gp", ".flv", ".wmv",
}
MAX_BYTES = int(os.getenv("MAX_UPLOAD_MB", "500")) * 1024 * 1024

app = FastAPI(title="Video Analysis & Validation", version="1.0.0")

# Lazily created so the server still boots (and shows a clear error) without a key.
_analyzer: VideoAnalyzer | None = None

# In-memory registry: video_id -> {"gemini_name", "filename", "analysis"}
VIDEOS: dict[str, dict] = {}


def get_analyzer() -> VideoAnalyzer:
    global _analyzer
    if _analyzer is None:
        _analyzer = VideoAnalyzer()
    return _analyzer


# --------------------------------------------------------------------------- #
#  Models
# --------------------------------------------------------------------------- #


class AskRequest(BaseModel):
    video_ids: list[str]
    question: str
    model: str | None = None


def resolve_model(requested: str | None) -> str:
    """Validate a client-selected model, falling back to the configured default."""
    requested = (requested or "").strip()
    if not requested:
        return configured_default_model()
    if not is_allowed_model(requested):
        raise HTTPException(400, f"Unknown model '{requested}'. Pick one from the dropdown.")
    return requested


# --------------------------------------------------------------------------- #
#  API
# --------------------------------------------------------------------------- #


@app.get("/api/health")
async def health():
    has_key = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    return {
        "status": "ok",
        "gemini_key_configured": has_key,
        "model": configured_default_model(),
        "videos_loaded": len(VIDEOS),
    }


@app.get("/api/models")
async def models():
    """Model options for the UI dropdown, plus the one to pre-select."""
    return {"models": list_available_models(), "default": configured_default_model()}


@app.post("/api/analyze")
async def analyze(
    files: list[UploadFile] = File(...),
    custom_instructions: str = Form(""),
    model: str = Form(""),
):
    if not files:
        raise HTTPException(400, "No files uploaded.")
    selected_model = resolve_model(model)
    try:
        analyzer = get_analyzer()
    except RuntimeError as e:
        raise HTTPException(500, str(e))

    results = []
    for file in files:
        ext = Path(file.filename or "").suffix.lower()
        if ext not in ALLOWED_EXT:
            results.append({
                "filename": file.filename,
                "error": f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXT))}",
            })
            continue

        tmp_dir = Path(tempfile.mkdtemp())
        tmp_path = tmp_dir / (file.filename or f"video{ext}")
        try:
            size = 0
            with open(tmp_path, "wb") as f:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise HTTPException(
                            413, f"'{file.filename}' exceeds the {MAX_BYTES // (1024*1024)}MB limit."
                        )
                    f.write(chunk)

            # Deterministic technical analysis (ffprobe) on the local file — runs
            # regardless of Gemini and degrades gracefully if ffprobe is absent.
            media_technical = await asyncio.to_thread(analyze_media, str(tmp_path))

            # Blocking Gemini work off the event loop.
            gemini_file = await asyncio.to_thread(
                analyzer.upload_and_wait, str(tmp_path), file.filename or tmp_path.name
            )
            analysis = await asyncio.to_thread(
                analyzer.analyze, gemini_file, custom_instructions, selected_model
            )

            video_id = uuid.uuid4().hex[:12]
            VIDEOS[video_id] = {
                "gemini_name": gemini_file.name,
                "filename": file.filename,
                "analysis": analysis,
            }
            results.append({
                "video_id": video_id,
                "filename": file.filename,
                "analysis": analysis,
                "media_technical": media_technical,
                "model": selected_model,
            })
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001  — surface per-file failures, keep going
            results.append({"filename": file.filename, "error": str(e)})
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    return {"results": results}


@app.post("/api/ask")
async def ask(body: AskRequest):
    if not body.question.strip():
        raise HTTPException(400, "Question cannot be empty.")
    if not body.video_ids:
        raise HTTPException(400, "Select at least one video to ask about.")
    selected_model = resolve_model(body.model)

    gemini_files = []
    for vid in body.video_ids:
        entry = VIDEOS.get(vid)
        if not entry:
            raise HTTPException(404, f"Video '{vid}' not found. Re-analyze it and try again.")
        gemini_files.append(entry["gemini_name"])

    try:
        analyzer = get_analyzer()
        # Resolve stored file names back to live handles.
        handles = [
            await asyncio.to_thread(analyzer.client.files.get, name=name)
            for name in gemini_files
        ]
        answer = await asyncio.to_thread(analyzer.ask, handles, body.question, selected_model)
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Q&A failed: {e}")

    return {"answer": answer, "model": selected_model}


# --------------------------------------------------------------------------- #
#  Static UI (mounted last so it doesn't shadow /api/*)
# --------------------------------------------------------------------------- #


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
