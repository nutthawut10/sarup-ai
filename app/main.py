import asyncio
import base64
import html as html_lib
import json
import os
import re
import secrets
import shutil
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from app.ai_client import (
    ASSIST_PROMPTS,
    GROQ_API_BASE,
    build_summary_system_prompt,
    call_ai_chat,
    check_ai_gateway_health,
    ensure_poonphol_structure,
    extract_template_html_from_upload,
    extract_text_from_upload,
    extract_text_from_url,
    extract_title_from_html,
    fetch_verified_web_enrichment,
    polish_report_structure,
    polish_transcript,
    append_web_reference_box,
    get_effective_ai_config,
    html_to_docx_bytes,
    html_to_markdown,
    html_to_plain_text,
    is_poonphol_template,
    markdown_to_clean_html,
    refine_document_with_findings,
    sanitize_thai_llm_output,
    smart_summarize_text,
    verify_summary_quality,
)
from app.audio_engine import (
    cancel_remote_whisper,
    kill_local_audio_job,
    transcribe_audio_file_async,
    transcribe_audio_path_async,
)
from app.config import APP_VERSION, COOKIE_NAME, DATA_DIR
from app.database import (
    PRIMARY_CORPORATE_MEMO_NAME,
    SECONDARY_CORPORATE_REPORT_NAME,
    apply_branding_to_corporate_html,
    check_db_health,
    get_all_settings,
    get_branding_settings,
    get_db,
    init_db,
    log_system_event,
    now_dt,
    now_str,
    now_thai_date_str,
    set_setting,
    update_branding_settings,
)
from app.security import (
    clear_auth_cookie,
    create_access_token,
    decode_access_token,
    hash_password,
    set_auth_cookie,
    verify_password,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Sarup AI — Smart Summarizer & Online Document Workspace",
    version=APP_VERSION,
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------
class RegisterPayload(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    email: str = Field("", max_length=255)
    display_name: str = Field("", max_length=255)


class LoginPayload(BaseModel):
    username: str
    password: str


class ChangePasswordPayload(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=6, max_length=128)


class FolderCreatePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    parent_id: Optional[int] = None


class FolderUpdatePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)


class DocumentCreatePayload(BaseModel):
    title: str = Field("เอกสารไม่มีชื่อ", max_length=500)
    content_html: str = Field("<p></p>")
    folder_id: Optional[int] = None
    source_type: str = Field("manual", max_length=32)
    tags: str = Field("", max_length=500)
    page_orientation: str = Field("portrait", max_length=16)


class DocumentUpdatePayload(BaseModel):
    title: Optional[str] = Field(None, max_length=500)
    content_html: Optional[str] = None
    folder_id: Optional[int] = None
    clear_folder: bool = False
    tags: Optional[str] = Field(None, max_length=500)
    page_orientation: Optional[str] = Field(None, max_length=16)
    create_version: bool = False


class SharePayload(BaseModel):
    is_shared: bool = True
    expires_days: Optional[int] = Field(None, ge=1, le=365)


class TemplateCreatePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    category: str = Field("General", max_length=64)
    description: str = Field("", max_length=1000)
    content_html: str = Field(..., min_length=1)
    is_global: bool = False


class AiAssistPayload(BaseModel):
    action: str = Field(..., max_length=32)
    text: str = Field(..., min_length=1)
    custom_prompt: Optional[str] = ""
    model: Optional[str] = None


class VerifyDocumentPayload(BaseModel):
    source_text: Optional[str] = None
    model: Optional[str] = None


class RefineDocumentPayload(BaseModel):
    missing_points: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    source_text: Optional[str] = None
    template_id: Optional[int] = None
    tone: str = Field("human_natural", max_length=32)
    detail_level: str = Field("deep", max_length=32)
    model: Optional[str] = None


class AdminUserPatchPayload(BaseModel):
    role: Optional[str] = None
    is_active: Optional[bool] = None
    display_name: Optional[str] = None
    new_password: Optional[str] = Field(None, min_length=6, max_length=128)


class AdminSettingsPatchPayload(BaseModel):
    ai_base_url: Optional[str] = None
    ai_api_key: Optional[str] = None
    ai_model: Optional[str] = None
    ai_provider: Optional[str] = None
    groq_api_key: Optional[str] = None
    groq_llm_model: Optional[str] = None
    groq_whisper_model: Optional[str] = None
    whisper_engine: Optional[str] = None
    web_enrich_default: Optional[bool] = None
    prompt_executive: Optional[str] = None
    prompt_bullets: Optional[str] = None
    prompt_meeting: Optional[str] = None
    prompt_custom: Optional[str] = None


class TestGroqPayload(BaseModel):
    groq_api_key: Optional[str] = None
    groq_llm_model: Optional[str] = None


class BrandingUpdatePayload(BaseModel):
    logo_height: Optional[int] = Field(None, ge=24, le=72)
    hashtag: Optional[str] = Field(None, max_length=120)
    department: Optional[str] = Field(None, max_length=200)
    accent_color: Optional[str] = Field(None, max_length=16)
    banner_color: Optional[str] = Field(None, max_length=16)


# ---------------------------------------------------------------------------
# Auth & Serialization Helpers
# ---------------------------------------------------------------------------
def _serialize_user(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "username": row["username"],
        "email": row.get("email") or "",
        "display_name": row.get("display_name") or row["username"],
        "role": row.get("role") or "user",
        "is_active": bool(row.get("is_active", 1)),
        "created_at": row.get("created_at") or "",
        "updated_at": row.get("updated_at") or "",
    }


def _extract_token(request: Request) -> Optional[str]:
    cookie_token = request.cookies.get(COOKIE_NAME)
    if cookie_token:
        return cookie_token
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return None


def get_current_user(request: Request) -> dict[str, Any]:
    token = _extract_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="กรุณาเข้าสู่ระบบก่อนใช้งาน")
    payload = decode_access_token(token)
    if not payload or not payload.get("sub"):
        raise HTTPException(status_code=401, detail="เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่")
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="โทเคนไม่ถูกต้อง")

    with get_db() as db:
        user = db.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))
    if not user or not bool(user.get("is_active", 1)):
        raise HTTPException(status_code=401, detail="บัญชีผู้ใช้ถูกระงับหรือไม่พบในระบบ")
    return _serialize_user(user)


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="ต้องใช้สิทธิ์ผู้ดูแลระบบ (Admin)")
    return user


def _normalize_orientation(val: Optional[str]) -> str:
    return "landscape" if (val or "").strip().lower() == "landscape" else "portrait"


def _serialize_doc(
    row: dict[str, Any],
    source_job: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    doc = {
        "id": int(row["id"]),
        "user_id": int(row["user_id"]),
        "folder_id": int(row["folder_id"]) if row.get("folder_id") is not None else None,
        "title": row.get("title") or "เอกสารไม่มีชื่อ",
        "content_html": row.get("content_html") or "",
        "content_text": row.get("content_text") or "",
        "source_type": row.get("source_type") or "manual",
        "tags": row.get("tags") or "",
        "page_orientation": row.get("page_orientation") or "portrait",
        "is_shared": bool(row.get("is_shared", 0)),
        "share_token": row.get("share_token"),
        "share_expires_at": row.get("share_expires_at"),
        "created_at": row.get("created_at") or "",
        "updated_at": row.get("updated_at") or "",
    }
    if source_job is not None:
        raw_src = (source_job.get("transcript_text") or "").strip() or (source_job.get("input_preview") or "").strip()
        doc["source_text"] = raw_src
        doc["transcript_text"] = raw_src
        doc["summary_meta"] = {
            "job_id": int(source_job["id"]),
            "source_type": source_job.get("source_type") or "",
            "mode": source_job.get("mode") or "",
            "model_name": source_job.get("model_name") or "",
            "duration_sec": float(source_job.get("duration_sec") or 0),
            "created_at": source_job.get("created_at") or "",
        }
    return doc


def _safe_filename(title: str, ext: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", (title or "document").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")[:100]
    if not cleaned:
        cleaned = "sarup_document"
    return f"{cleaned}.{ext}"


def _content_disposition(filename: str) -> str:
    ascii_fallback = re.sub(r"[^\x20-\x7E]", "_", filename)
    ascii_fallback = ascii_fallback.replace('"', "")
    if not ascii_fallback.strip("_."):
        ext = filename.rsplit(".", 1)[-1] if "." in filename else "bin"
        ascii_fallback = f"sarup_document.{ext}"
    encoded = quote(filename, safe="")
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded}"


def _load_accessible_template(db: Any, template_id: Optional[int], user_id: int) -> Optional[dict[str, Any]]:
    if not template_id:
        return None
    return db.fetchone(
        "SELECT id, name, content_html FROM templates WHERE id = ? AND (is_global = 1 OR created_by = ?)",
        (template_id, user_id),
    )


# ---------------------------------------------------------------------------
# Health Check (3-Point)
# ---------------------------------------------------------------------------
@app.get("/api/health")
async def api_health():
    db_check = check_db_health()
    ai_check = await check_ai_gateway_health()
    overall_ok = bool(db_check["ok"] and ai_check["ok"])
    return {
        "ok": overall_ok,
        "status": "ok" if overall_ok else "degraded",
        "timestamp": now_str(),
        "checks": {
            "backend": {
                "ok": True,
                "status": "ok",
                "version": APP_VERSION,
            },
            "database": db_check,
            "ai_gateway": ai_check,
        },
    }


# ---------------------------------------------------------------------------
# Corporate Branding & Logo Upload Endpoints
# ---------------------------------------------------------------------------
MAX_LOGO_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_UPLOAD_BYTES = 150 * 1024 * 1024  # 150 MB
UPLOAD_CHUNK_BYTES = 1024 * 1024  # 1 MB streaming chunks
UPLOADS_DIR = DATA_DIR / "uploads"


def _ensure_uploads_dir() -> Path:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    return UPLOADS_DIR


async def _persist_upload_stream(
    upload: Any,
    user_id: int,
    file_type: str = "document",
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> dict[str, Any]:
    """Stream an UploadFile directly into data/uploads/ in 1 MB chunks and register in uploaded_files."""
    orig_name = (getattr(upload, "filename", "") or "upload.bin").strip()
    orig_name = Path(orig_name).name or "upload.bin"
    ext = re.sub(r"[^a-zA-Z0-9.]", "", Path(orig_name).suffix.lower())[:12] or ".bin"
    mime_type = str(getattr(upload, "content_type", "") or "").strip()[:120]
    stored_name = f"{secrets.token_hex(12)}{ext}"
    dest_path = _ensure_uploads_dir() / stored_name

    total = 0
    try:
        with open(dest_path, "wb") as out_f:
            while True:
                chunk = await upload.read(UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    max_mb = max_bytes // (1024 * 1024)
                    raise HTTPException(
                        status_code=413,
                        detail=f"ขนาดไฟล์เกินกำหนด (สูงสุด {max_mb} MB)",
                    )
                out_f.write(chunk)
    except Exception:
        if dest_path.exists():
            try:
                dest_path.unlink()
            except OSError:
                pass
        raise

    if total <= 0:
        if dest_path.exists():
            try:
                dest_path.unlink()
            except OSError:
                pass
        raise HTTPException(status_code=400, detail="ไฟล์ที่อัปโหลดว่างเปล่า")

    now = now_str()
    with get_db() as db:
        rec_id = db.insert(
            """
            INSERT INTO uploaded_files (user_id, original_name, stored_name, file_type, mime_type, size_bytes, document_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (user_id, orig_name[:500], stored_name, file_type[:32], mime_type, total, now),
        )
    return {
        "id": rec_id,
        "original_name": orig_name,
        "stored_name": stored_name,
        "path": str(dest_path),
        "file_type": file_type,
        "mime_type": mime_type,
        "size_bytes": total,
        "created_at": now,
    }


def _link_upload_to_document(upload_id: Optional[int], document_id: int) -> None:
    if not upload_id:
        return
    try:
        with get_db() as db:
            db.execute("UPDATE uploaded_files SET document_id = ? WHERE id = ?", (document_id, upload_id))
    except Exception:
        pass


async def _stream_upload_to_tempfile(
    upload: Any,
    suffix: str = ".bin",
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> tuple[str, int]:
    """Stream an UploadFile to a temporary file in 1 MB chunks without holding 150 MB in RAM."""
    tmp_path = ""
    total = 0
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix or ".bin") as tmp:
            tmp_path = tmp.name
            while True:
                chunk = await upload.read(UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    max_mb = max_bytes // (1024 * 1024)
                    raise HTTPException(
                        status_code=413,
                        detail=f"ขนาดไฟล์เกินกำหนด (สูงสุด {max_mb} MB)",
                    )
                tmp.write(chunk)
        return tmp_path, total
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


async def _read_upload_limited(upload: Any, max_bytes: int = MAX_UPLOAD_BYTES) -> bytes:
    buf = bytearray()
    while True:
        chunk = await upload.read(UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        if len(buf) + len(chunk) > max_bytes:
            max_mb = max_bytes // (1024 * 1024)
            raise HTTPException(
                status_code=413,
                detail=f"ขนาดไฟล์เกินกำหนด (สูงสุด {max_mb} MB)",
            )
        buf.extend(chunk)
    return bytes(buf)


def _validate_and_encode_logo(filename: str, data: bytes) -> str:
    if not data:
        raise ValueError("ไฟล์โลโก้ว่างเปล่า")
    if len(data) > MAX_LOGO_BYTES:
        raise ValueError("ขนาดไฟล์โลโก้ต้องไม่เกิน 5 MB")

    ext = Path(filename or "").suffix.lower()
    if ext == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("ไฟล์ .png ไม่ถูกต้อง (magic bytes ไม่ตรง)")
        mime = "image/png"
    elif ext in (".jpg", ".jpeg"):
        if not data.startswith(b"\xff\xd8\xff"):
            raise ValueError("ไฟล์ .jpg/.jpeg ไม่ถูกต้อง")
        mime = "image/jpeg"
    elif ext == ".webp":
        if not (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            raise ValueError("ไฟล์ .webp ไม่ถูกต้อง")
        mime = "image/webp"
    elif ext == ".svg":
        svg_text = data.decode("utf-8", errors="ignore")
        if "<svg" not in svg_text.lower():
            raise ValueError("ไฟล์ .svg ไม่ถูกต้อง")
        # Sanitize potentially unsafe tags/handlers in SVG
        svg_clean = re.sub(r"(?is)<script.*?>.*?</script>", "", svg_text)
        svg_clean = re.sub(r"(?i)\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", svg_clean)
        svg_clean = re.sub(r"(?i)javascript:", "", svg_clean)
        data = svg_clean.encode("utf-8")
        mime = "image/svg+xml"
    else:
        raise ValueError("รองรับเฉพาะไฟล์โลโก้ .png, .jpg, .jpeg, .webp และ .svg เท่านั้น")

    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}"


@app.get("/api/branding")
def api_get_branding():
    return {"ok": True, "branding": get_branding_settings()}


@app.post("/api/branding/logo")
async def api_upload_branding_logo(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    form = await request.form()
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(status_code=400, detail="กรุณาอัปโหลดไฟล์โลโก้ (PNG, JPG, WebP, SVG)")

    filename = getattr(upload, "filename", "") or "logo.png"
    data = await upload.read()
    try:
        data_url = _validate_and_encode_logo(filename, data)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    branding = update_branding_settings({"logo_data_url": data_url})
    log_system_event(user["id"], "branding.logo.upload", 200, details=f"file={filename} bytes={len(data)}")
    return {"ok": True, "branding": branding}


@app.delete("/api/branding/logo")
def api_delete_branding_logo(user: dict[str, Any] = Depends(get_current_user)):
    branding = update_branding_settings({"logo_data_url": ""})
    log_system_event(user["id"], "branding.logo.reset", 200, details="Reset to default Poonphol SVG")
    return {"ok": True, "branding": branding}


@app.put("/api/branding")
def api_update_branding(
    payload: BrandingUpdatePayload,
    user: dict[str, Any] = Depends(get_current_user),
):
    branding = update_branding_settings(payload.model_dump(exclude_none=True))
    log_system_event(user["id"], "branding.update", 200, details=f"height={branding['logo_height']} accent={branding['accent_color']}")
    return {"ok": True, "branding": branding}


# ---------------------------------------------------------------------------
# Auth Endpoints
# ---------------------------------------------------------------------------
@app.post("/api/auth/register")
def api_register(payload: RegisterPayload, request: Request, response: Response):
    username = payload.username.strip()
    if not re.match(r"^[A-Za-z0-9_.-]{3,64}$", username):
        raise HTTPException(
            status_code=400,
            detail="ชื่อผู้ใช้ต้องประกอบด้วยตัวอักษรภาษาอังกฤษ ตัวเลข หรือ _ . - (3-64 ตัวอักษร)",
        )
    now = now_str()
    display_name = payload.display_name.strip() or username
    email = payload.email.strip()

    with get_db() as db:
        existing = db.fetchone("SELECT id FROM users WHERE username = ?", (username,))
        if existing:
            raise HTTPException(status_code=409, detail="ชื่อผู้ใช้นี้มีอยู่ในระบบแล้ว")
        user_id = db.insert(
            """
            INSERT INTO users (username, email, display_name, password_hash, role, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'user', 1, ?, ?)
            """,
            (username, email, display_name, hash_password(payload.password), now, now),
        )
        user_row = db.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))

    token = create_access_token(user_id, username, "user")
    set_auth_cookie(response, token, request)
    log_system_event(user_id, "auth.register", 200, details=f"User registered: {username}")
    return {"ok": True, "user": _serialize_user(user_row)}


@app.post("/api/auth/login")
def api_login(payload: LoginPayload, request: Request, response: Response):
    username = payload.username.strip()
    with get_db() as db:
        user_row = db.fetchone("SELECT * FROM users WHERE username = ?", (username,))

    if not user_row or not verify_password(payload.password, user_row["password_hash"]):
        log_system_event(None, "auth.login_failed", 401, details=f"Failed login for {username}")
        raise HTTPException(status_code=401, detail="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")

    if not bool(user_row.get("is_active", 1)):
        raise HTTPException(status_code=403, detail="บัญชีนี้ถูกระงับการใช้งาน")

    user = _serialize_user(user_row)
    token = create_access_token(user["id"], user["username"], user["role"])
    set_auth_cookie(response, token, request)
    log_system_event(user["id"], "auth.login", 200, details=f"Login: {username}")
    return {"ok": True, "user": user}


@app.post("/api/auth/logout")
def api_logout(response: Response):
    clear_auth_cookie(response)
    return {"ok": True}


@app.get("/api/auth/me")
def api_me(user: dict[str, Any] = Depends(get_current_user)):
    return {"ok": True, "user": user}


@app.post("/api/auth/change-password")
def api_change_password(
    payload: ChangePasswordPayload,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        row = db.fetchone("SELECT password_hash FROM users WHERE id = ?", (user["id"],))
        if not row or not verify_password(payload.current_password, row["password_hash"]):
            raise HTTPException(status_code=400, detail="รหัสผ่านปัจจุบันไม่ถูกต้อง")
        db.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (hash_password(payload.new_password), now_str(), user["id"]),
        )
    log_system_event(user["id"], "auth.change_password", 200, details="Password updated")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Audio Transcription Endpoint
# ---------------------------------------------------------------------------
@app.post("/api/audio/transcribe")
async def api_audio_transcribe(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    form = await request.form()
    upload = form.get("file")
    language = str(form.get("language") or "auto").strip().lower()

    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(status_code=400, detail="กรุณาอัปโหลดไฟล์เสียง (file)")

    filename = getattr(upload, "filename", "") or "recording.mp3"
    t0 = time.perf_counter()

    try:
        saved = await _persist_upload_stream(upload, user["id"], file_type="audio", max_bytes=MAX_UPLOAD_BYTES)
        result = await transcribe_audio_path_async(saved["path"], filename, language=language)
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as exc:
        log_system_event(user["id"], "audio.transcribe.failed", 500, details=str(exc))
        raise HTTPException(status_code=500, detail=f"ไม่สามารถถอดเสียงได้: {exc}")

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    log_system_event(
        user["id"],
        "audio.transcribe",
        200,
        ai_latency_ms=elapsed_ms,
        details=f"file={filename} lang={result['language']} dur={result['duration_sec']}s",
    )
    return {"ok": True, **result}


# ---------------------------------------------------------------------------
# AI Summarizer & Assistant Endpoints
# ---------------------------------------------------------------------------
@app.post("/api/summarize")
async def api_summarize(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    content_type = (request.headers.get("content-type") or "").lower()
    source_type = "text"
    mode = "executive"
    detail_level = "deep"
    tone = "human_natural"
    language = "auto"
    text_input = ""
    url_input = ""
    transcript_input = ""
    custom_prompt = ""
    title_input = ""
    folder_id: Optional[int] = None
    template_id: Optional[int] = None
    model_override: Optional[str] = None
    uploaded_filename = ""
    uploaded_bytes: Optional[bytes] = None
    uploaded_temp_path = ""
    uploaded_file_record_id: Optional[int] = None

    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        source_type = str(form.get("source_type") or "text").strip().lower()
        mode = str(form.get("mode") or "executive").strip().lower()
        detail_level = str(form.get("detail_level") or "deep").strip().lower()
        tone = str(form.get("tone") or "human_natural").strip().lower()
        language = str(form.get("language") or "auto").strip().lower()
        text_input = str(form.get("text") or "").strip()
        url_input = str(form.get("url") or "").strip()
        transcript_input = str(form.get("transcript") or "").strip()
        custom_prompt = str(form.get("custom_prompt") or "").strip()
        title_input = str(form.get("title") or "").strip()
        model_override = str(form.get("model") or "").strip() or None

        raw_fid = str(form.get("folder_id") or "").strip()
        if raw_fid.isdigit():
            folder_id = int(raw_fid)
        raw_tid = str(form.get("template_id") or "").strip()
        if raw_tid.isdigit():
            template_id = int(raw_tid)

        upload = form.get("file")
        if upload is not None and hasattr(upload, "read"):
            uploaded_filename = getattr(upload, "filename", "") or ""
            ftype = "audio" if source_type == "audio" else "document"
            saved_rec = await _persist_upload_stream(upload, user["id"], file_type=ftype, max_bytes=MAX_UPLOAD_BYTES)
            uploaded_file_record_id = saved_rec["id"]
            if source_type == "audio":
                uploaded_temp_path = saved_rec["path"]
            else:
                uploaded_bytes = Path(saved_rec["path"]).read_bytes()
    else:
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="รูปแบบคำขอไม่ถูกต้อง (รองรับ JSON หรือ Multipart)")
        source_type = str(body.get("source_type") or "text").strip().lower()
        mode = str(body.get("mode") or "executive").strip().lower()
        detail_level = str(body.get("detail_level") or "deep").strip().lower()
        tone = str(body.get("tone") or "human_natural").strip().lower()
        language = str(body.get("language") or "auto").strip().lower()
        text_input = str(body.get("text") or "").strip()
        url_input = str(body.get("url") or "").strip()
        transcript_input = str(body.get("transcript") or "").strip()
        custom_prompt = str(body.get("custom_prompt") or "").strip()
        title_input = str(body.get("title") or "").strip()
        model_override = str(body.get("model") or "").strip() or None

        if body.get("folder_id") not in (None, "", 0, "0"):
            try:
                folder_id = int(body["folder_id"])
            except (TypeError, ValueError):
                folder_id = None
        if body.get("web_enrich") is not None:
            web_enrich = str(body.get("web_enrich")).strip().lower() in ("1", "true", "yes", "on")
        if str(body.get("template_id") or "").strip() == "ppg_context":
            ppg_context_mode = True
            template_id = None
        elif body.get("template_id") not in (None, "", 0, "0"):
            try:
                template_id = int(body["template_id"])
            except (TypeError, ValueError):
                template_id = None
        if body.get("upload_id") not in (None, "", 0, "0"):
            try:
                reused = _resolve_reused_upload(int(body["upload_id"]), user)
                uploaded_file_record_id = reused["id"]
                uploaded_filename = reused["original_name"]
                uploaded_path = reused["path"]
                if reused["file_type"] == "audio":
                    source_type = "audio"
                elif source_type not in ("file", "audio"):
                    source_type = "file"
            except HTTPException:
                raise
            except (TypeError, ValueError):
                pass

    if source_type not in ("text", "file", "url", "audio"):
        raise HTTPException(status_code=400, detail="source_type ต้องเป็น text, file, url หรือ audio")
    if mode not in ("executive", "bullets", "meeting", "custom"):
        mode = "executive"
    if detail_level not in ("concise", "standard", "deep"):
        detail_level = "deep"
    if tone not in ("human_natural", "corporate_memo", "executive", "team", "academic"):
        tone = "human_natural"

    extracted_text = ""
    fallback_title = title_input
    transcript_meta: Optional[dict[str, Any]] = None
    t_start = time.perf_counter()

    try:
        if source_type == "text":
            extracted_text = text_input or transcript_input
            if not extracted_text:
                raise ValueError("กรุณาวางข้อความที่ต้องการสรุป")
            if not fallback_title:
                fallback_title = "บทสรุปจากข้อความ"
        elif source_type == "file":
            if not uploaded_bytes or not uploaded_filename:
                raise ValueError("กรุณาอัปโหลดไฟล์ (.pdf, .docx, .txt, .md)")
            extracted_text = extract_text_from_upload(uploaded_filename, uploaded_bytes)
            if not extracted_text:
                raise ValueError("ไม่สามารถดึงข้อความจากไฟล์นี้ได้ (ไฟล์อาจว่างหรือเป็นภาพสแกน)")
            if not fallback_title:
                fallback_title = f"สรุปไฟล์: {Path(uploaded_filename).stem}"
        elif source_type == "url":
            if not url_input:
                raise ValueError("กรุณาระบุ URL ที่ต้องการสรุป")
            extracted_text, page_title = await extract_text_from_url(url_input)
            if not extracted_text:
                raise ValueError("ไม่พบเนื้อหาข้อความที่สามารถสรุปได้จาก URL นี้")
            if not fallback_title:
                fallback_title = f"สรุปเว็บ: {page_title}" if page_title else "สรุปเนื้อหาจากเว็บไซต์"
        elif source_type == "audio":
            if uploaded_temp_path and uploaded_filename:
                tr = await transcribe_audio_path_async(uploaded_temp_path, uploaded_filename, language=language)
                extracted_text = tr["transcript"]
                transcript_meta = {
                    "language": tr["language"],
                    "duration_sec": tr["duration_sec"],
                    "segments_count": len(tr["segments"]),
                }
                if not extracted_text:
                    raise ValueError("ไม่พบเสียงพูดในไฟล์เสียงที่อัปโหลด")
                if not fallback_title:
                    fallback_title = f"สรุปเสียง: {Path(uploaded_filename).stem}"
            elif uploaded_bytes and uploaded_filename:
                tr = await transcribe_audio_file_async(uploaded_filename, uploaded_bytes, language=language)
                extracted_text = tr["transcript"]
                transcript_meta = {
                    "language": tr["language"],
                    "duration_sec": tr["duration_sec"],
                    "segments_count": len(tr["segments"]),
                }
                if not extracted_text:
                    raise ValueError("ไม่พบเสียงพูดในไฟล์เสียงที่อัปโหลด")
                if not fallback_title:
                    fallback_title = f"สรุปเสียง: {Path(uploaded_filename).stem}"
            else:
                extracted_text = transcript_input or text_input
                if not extracted_text:
                    raise ValueError("กรุณาอัปโหลดไฟล์เสียงหรือบันทึกเสียงพูดก่อนสรุป")
                if not fallback_title:
                    fallback_title = "สรุปบันทึกเสียงการประชุม"
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"ไม่สามารถดึงเนื้อหาต้นฉบับได้: {exc}")

    # Load optional template for template-guided generation
    tpl_html: Optional[str] = None
    tpl_name: Optional[str] = None
    if template_id:
        with get_db() as db:
            tpl_row = _load_accessible_template(db, template_id, user["id"])
        if tpl_row:
            tpl_html = tpl_row.get("content_html") or None
            tpl_name = tpl_row.get("name") or None

    stored_source = extracted_text[:120_000]
    input_preview = re.sub(r"\s+", " ", extracted_text).strip()[:300]

    cfg = get_effective_ai_config()
    date_th = now_thai_date_str()
    author_name = user.get("display_name") or user.get("username") or "ผู้จัดทำเอกสาร"
    use_poonphol = is_poonphol_template(tpl_name, tpl_html) or (tone == "corporate_memo")
    is_dual_sign = bool(tpl_html and "corp-sign-dual" in tpl_html)

    system_prompt = build_summary_system_prompt(
        mode=mode,
        detail_level=detail_level,
        tone=tone,
        custom_prompt=custom_prompt,
        template_html=tpl_html,
        template_name=tpl_name,
        cfg=cfg,
        date_th=date_th,
        author=author_name,
    )

    try:
        ai_res = await smart_summarize_text(
            extracted_text[:400_000],
            system_prompt=system_prompt,
            model=model_override,
        )
    except Exception as exc:
        duration_sec = round(time.perf_counter() - t_start, 2)
        with get_db() as db:
            db.insert(
                """
                INSERT INTO summary_jobs
                    (user_id, document_id, source_type, input_preview, transcript_text, mode, prompt_used, model_name, status, duration_sec, error_msg, created_at)
                VALUES (?, NULL, ?, ?, ?, ?, ?, ?, 'failed', ?, ?, ?)
                """,
                (
                    user["id"],
                    source_type,
                    input_preview,
                    stored_source,
                    mode,
                    system_prompt[:1500],
                    model_override or cfg["model"],
                    duration_sec,
                    str(exc)[:1000],
                    now_str(),
                ),
            )
        log_system_event(user["id"], "ai.summarize.failed", 502, details=str(exc))
        raise HTTPException(status_code=502, detail=f"AI Gateway ไม่สามารถสรุปเนื้อหาได้: {exc}")

    summary_html = sanitize_thai_llm_output(markdown_to_clean_html(ai_res["content"]))
    doc_title = title_input or extract_title_from_html(summary_html, fallback=fallback_title)
    if use_poonphol:
        summary_html = ensure_poonphol_structure(
            summary_html,
            title=doc_title,
            author=author_name,
            date_th=date_th,
            is_dual_sign=is_dual_sign,
            branding=get_branding_settings(),
        )
    summary_text = html_to_plain_text(summary_html)
    ai_latency_ms = ai_res["latency_ms"]
    model_used = ai_res["model_used"]
    duration_sec = round(time.perf_counter() - t_start, 2)
    now = now_str()

    with get_db() as db:
        if folder_id is not None:
            f_row = db.fetchone(
                "SELECT id FROM folders WHERE id = ? AND user_id = ?",
                (folder_id, user["id"]),
            )
            if not f_row:
                folder_id = None

        doc_id = db.insert(
            """
            INSERT INTO documents
                (user_id, folder_id, title, content_html, content_text, source_type, tags, page_orientation, is_shared, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'portrait', 0, ?, ?)
            """,
            (
                user["id"],
                folder_id,
                doc_title,
                summary_html,
                summary_text,
                source_type,
                mode,
                now,
                now,
            ),
        )
        if uploaded_file_record_id:
            db.execute(
                "UPDATE uploaded_files SET document_id = ? WHERE id = ?",
                (doc_id, uploaded_file_record_id),
            )
        db.insert(
            """
            INSERT INTO document_versions (document_id, version_number, title, content_html, created_at)
            VALUES (?, 1, ?, ?, ?)
            """,
            (doc_id, doc_title, summary_html, now),
        )
        job_id = db.insert(
            """
            INSERT INTO summary_jobs
                (user_id, document_id, source_type, input_preview, transcript_text, mode, prompt_used, model_name, status, duration_sec, error_msg, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, '', ?)
            """,
            (
                user["id"],
                doc_id,
                source_type,
                input_preview,
                stored_source,
                mode,
                system_prompt[:1500],
                model_used,
                duration_sec,
                now,
            ),
        )
        doc_row = db.fetchone("SELECT * FROM documents WHERE id = ?", (doc_id,))
        job_row = db.fetchone("SELECT * FROM summary_jobs WHERE id = ?", (job_id,))

    log_system_event(
        user["id"],
        "ai.summarize",
        200,
        ai_latency_ms=ai_latency_ms,
        details=f"doc_id={doc_id} source={source_type} mode={mode} detail={detail_level} tone={tone} tpl={template_id or 0} model={model_used}",
    )

    resp_payload: dict[str, Any] = {
        "ok": True,
        "document": _serialize_doc(doc_row, source_job=job_row),
        "job": job_row,
        "ai_latency_ms": ai_latency_ms,
    }
    if transcript_meta:
        resp_payload["transcript_meta"] = transcript_meta
    return resp_payload


@app.post("/api/ai/assist")
async def api_ai_assist(
    payload: AiAssistPayload,
    user: dict[str, Any] = Depends(get_current_user),
):
    action = payload.action.strip().lower()
    if action not in ASSIST_PROMPTS:
        raise HTTPException(
            status_code=400,
            detail="action ไม่ถูกต้อง (รองรับ formal, expand, shorten, translate_en, translate_th, action_items, custom)",
        )
    instruction = ASSIST_PROMPTS[action]
    if action == "custom":
        cp = (payload.custom_prompt or "").strip()
        if not cp:
            raise HTTPException(status_code=400, detail="กรุณาระบุคำสั่ง custom_prompt")
        instruction = f"{instruction}\nคำสั่ง: {cp}"
    elif payload.custom_prompt:
        instruction = f"{instruction}\nเพิ่มเติม: {payload.custom_prompt.strip()}"

    messages = [
        {"role": "system", "content": instruction},
        {"role": "user", "content": payload.text[:24_000]},
    ]
    try:
        ai_res = await call_ai_chat(messages, model=payload.model)
    except Exception as exc:
        log_system_event(user["id"], "ai.assist.failed", 502, details=f"action={action} err={exc}")
        raise HTTPException(status_code=502, detail=f"AI Assistant ไม่สามารถประมวลผลได้: {exc}")

    result_html = markdown_to_clean_html(ai_res["content"])
    result_text = html_to_plain_text(result_html)
    log_system_event(
        user["id"],
        f"ai.assist.{action}",
        200,
        ai_latency_ms=ai_res["latency_ms"],
        details=f"model={ai_res['model_used']}",
    )
    return {
        "ok": True,
        "result_html": result_html,
        "result_text": result_text,
        "model_used": ai_res["model_used"],
        "ai_latency_ms": ai_res["latency_ms"],
    }


# ---------------------------------------------------------------------------
# Folders Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/folders")
def api_list_folders(user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as db:
        rows = db.fetchall(
            """
            SELECT f.id, f.user_id, f.name, f.parent_id, f.created_at,
                   (SELECT COUNT(*) FROM documents d WHERE d.folder_id = f.id AND d.user_id = f.user_id) AS doc_count
            FROM folders f
            WHERE f.user_id = ?
            ORDER BY f.name ASC
            """,
            (user["id"],),
        )
    return {"ok": True, "folders": rows}


@app.post("/api/folders")
def api_create_folder(
    payload: FolderCreatePayload,
    user: dict[str, Any] = Depends(get_current_user),
):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="กรุณาระบุชื่อโฟลเดอร์")
    now = now_str()
    with get_db() as db:
        fid = db.insert(
            "INSERT INTO folders (user_id, name, parent_id, created_at) VALUES (?, ?, ?, ?)",
            (user["id"], name, payload.parent_id, now),
        )
        folder = db.fetchone("SELECT * FROM folders WHERE id = ?", (fid,))
    folder["doc_count"] = 0
    return {"ok": True, "folder": folder}


@app.put("/api/folders/{folder_id}")
def api_update_folder(
    folder_id: int,
    payload: FolderUpdatePayload,
    user: dict[str, Any] = Depends(get_current_user),
):
    name = payload.name.strip()
    with get_db() as db:
        row = db.fetchone("SELECT id FROM folders WHERE id = ? AND user_id = ?", (folder_id, user["id"]))
        if not row:
            raise HTTPException(status_code=404, detail="ไม่พบโฟลเดอร์")
        db.execute("UPDATE folders SET name = ? WHERE id = ?", (name, folder_id))
        updated = db.fetchone("SELECT * FROM folders WHERE id = ?", (folder_id,))
    return {"ok": True, "folder": updated}


@app.delete("/api/folders/{folder_id}")
def api_delete_folder(
    folder_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        row = db.fetchone("SELECT id FROM folders WHERE id = ? AND user_id = ?", (folder_id, user["id"]))
        if not row:
            raise HTTPException(status_code=404, detail="ไม่พบโฟลเดอร์")
        db.execute(
            "UPDATE documents SET folder_id = NULL WHERE folder_id = ? AND user_id = ?",
            (folder_id, user["id"]),
        )
        db.execute("DELETE FROM folders WHERE id = ? AND user_id = ?", (folder_id, user["id"]))
    return {"ok": True}


# ---------------------------------------------------------------------------
# Documents, Versions, Verify & Refine Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/documents")
def api_list_documents(
    folder_id: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    tag: Optional[str] = Query(None),
    user: dict[str, Any] = Depends(get_current_user),
):
    clauses = ["user_id = ?"]
    params: list[Any] = [user["id"]]

    if folder_id is not None and folder_id.strip() != "":
        if folder_id.strip().lower() in ("none", "null", "unfiled"):
            clauses.append("folder_id IS NULL")
        elif folder_id.strip().isdigit():
            clauses.append("folder_id = ?")
            params.append(int(folder_id.strip()))

    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append("(title LIKE ? OR content_text LIKE ? OR tags LIKE ?)")
        params.extend([like, like, like])

    if tag and tag.strip():
        clauses.append("tags LIKE ?")
        params.append(f"%{tag.strip()}%")

    where_sql = " AND ".join(clauses)
    with get_db() as db:
        rows = db.fetchall(
            f"SELECT * FROM documents WHERE {where_sql} ORDER BY updated_at DESC, id DESC",
            tuple(params),
        )
    return {"ok": True, "documents": [_serialize_doc(r) for r in rows]}


@app.post("/api/documents")
def api_create_document(
    payload: DocumentCreatePayload,
    user: dict[str, Any] = Depends(get_current_user),
):
    now = now_str()
    title = (payload.title or "เอกสารไม่มีชื่อ").strip()
    content_html = payload.content_html or "<p></p>"
    content_text = html_to_plain_text(content_html)
    orientation = _normalize_orientation(payload.page_orientation)

    with get_db() as db:
        folder_id = payload.folder_id
        if folder_id is not None:
            f_row = db.fetchone("SELECT id FROM folders WHERE id = ? AND user_id = ?", (folder_id, user["id"]))
            if not f_row:
                folder_id = None

        doc_id = db.insert(
            """
            INSERT INTO documents
                (user_id, folder_id, title, content_html, content_text, source_type, tags, page_orientation, is_shared, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                user["id"],
                folder_id,
                title,
                content_html,
                content_text,
                payload.source_type or "manual",
                payload.tags or "",
                orientation,
                now,
                now,
            ),
        )
        db.insert(
            """
            INSERT INTO document_versions (document_id, version_number, title, content_html, created_at)
            VALUES (?, 1, ?, ?, ?)
            """,
            (doc_id, title, content_html, now),
        )
        doc_row = db.fetchone("SELECT * FROM documents WHERE id = ?", (doc_id,))

    return {"ok": True, "document": _serialize_doc(doc_row)}


@app.get("/api/documents/{doc_id}")
def api_get_document(
    doc_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        row = db.fetchone("SELECT * FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
        if not row:
            raise HTTPException(status_code=404, detail="ไม่พบเอกสาร")
        job_row = db.fetchone(
            """
            SELECT id, source_type, input_preview, transcript_text, mode, model_name, duration_sec, created_at
            FROM summary_jobs
            WHERE document_id = ? AND user_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (doc_id, user["id"]),
        )
    doc = _serialize_doc(row, source_job=job_row)
    if "source_text" not in doc:
        doc["source_text"] = ""
        doc["transcript_text"] = ""
    return {"ok": True, "document": doc}


@app.put("/api/documents/{doc_id}")
def api_update_document(
    doc_id: int,
    payload: DocumentUpdatePayload,
    user: dict[str, Any] = Depends(get_current_user),
):
    now = now_str()
    with get_db() as db:
        existing = db.fetchone("SELECT * FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
        if not existing:
            raise HTTPException(status_code=404, detail="ไม่พบเอกสาร")

        new_title = (
            (payload.title.strip() or "เอกสารไม่มีชื่อ")
            if payload.title is not None
            else (existing["title"] or "เอกสารไม่มีชื่อ")
        )
        new_html = payload.content_html if payload.content_html is not None else existing["content_html"]
        new_text = html_to_plain_text(new_html)
        new_tags = payload.tags if payload.tags is not None else existing["tags"]
        new_orient = (
            _normalize_orientation(payload.page_orientation)
            if payload.page_orientation is not None
            else existing["page_orientation"]
        )

        new_folder_id = existing["folder_id"]
        if payload.clear_folder:
            new_folder_id = None
        elif payload.folder_id is not None:
            f_row = db.fetchone(
                "SELECT id FROM folders WHERE id = ? AND user_id = ?",
                (payload.folder_id, user["id"]),
            )
            new_folder_id = payload.folder_id if f_row else None

        db.execute(
            """
            UPDATE documents
            SET title = ?, content_html = ?, content_text = ?, folder_id = ?, tags = ?, page_orientation = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (new_title, new_html, new_text, new_folder_id, new_tags, new_orient, now, doc_id, user["id"]),
        )

        if payload.create_version:
            max_row = db.fetchone(
                "SELECT MAX(version_number) AS max_ver FROM document_versions WHERE document_id = ?",
                (doc_id,),
            )
            next_ver = int((max_row or {}).get("max_ver") or 0) + 1
            db.insert(
                """
                INSERT INTO document_versions (document_id, version_number, title, content_html, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (doc_id, next_ver, new_title, new_html, now),
            )

        updated = db.fetchone("SELECT * FROM documents WHERE id = ?", (doc_id,))

    return {"ok": True, "document": _serialize_doc(updated)}


@app.delete("/api/documents/{doc_id}")
def api_delete_document(
    doc_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        existing = db.fetchone("SELECT id FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
        if not existing:
            raise HTTPException(status_code=404, detail="ไม่พบเอกสาร")
        db.execute("DELETE FROM document_versions WHERE document_id = ?", (doc_id,))
        db.execute("UPDATE summary_jobs SET document_id = NULL WHERE document_id = ?", (doc_id,))
        db.execute("UPDATE uploaded_files SET document_id = NULL WHERE document_id = ?", (doc_id,))
        db.execute("UPDATE background_jobs SET document_id = NULL WHERE document_id = ?", (doc_id,))
        db.execute("DELETE FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
    return {"ok": True}


@app.post("/api/documents/{doc_id}/verify")
async def api_verify_document(
    doc_id: int,
    payload: Optional[VerifyDocumentPayload] = Body(default=None),
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        doc = db.fetchone("SELECT * FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
        if not doc:
            raise HTTPException(status_code=404, detail="ไม่พบเอกสาร")
        job = db.fetchone(
            """
            SELECT transcript_text, input_preview
            FROM summary_jobs
            WHERE document_id = ? AND user_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (doc_id, user["id"]),
        )

    source_text = ""
    if payload and payload.source_text and payload.source_text.strip():
        source_text = payload.source_text.strip()
    elif job:
        source_text = (job.get("transcript_text") or "").strip() or (job.get("input_preview") or "").strip()

    doc_text = (doc.get("content_text") or "").strip() or html_to_plain_text(doc.get("content_html") or "")
    if len(doc_text) < 5:
        raise HTTPException(status_code=400, detail="เอกสารยังไม่มีเนื้อหาเพียงพอสำหรับตรวจสอบความถูกต้อง")

    try:
        res = await verify_summary_quality(
            doc_title=doc.get("title") or "เอกสาร",
            doc_text=doc_text,
            source_text=source_text,
            model=payload.model if payload else None,
        )
    except Exception as exc:
        log_system_event(user["id"], "doc.verify.failed", 502, details=f"doc_id={doc_id} err={exc}")
        raise HTTPException(status_code=502, detail=f"ไม่สามารถตรวจสอบเอกสารได้: {exc}")

    log_system_event(
        user["id"],
        "doc.verify",
        200,
        ai_latency_ms=res["ai_latency_ms"],
        details=f"doc_id={doc_id} score={res['score']} acc={res['accuracy_score']} comp={res['completeness_score']}",
    )
    return {"ok": True, **res}


@app.post("/api/documents/{doc_id}/refine")
async def api_refine_document(
    doc_id: int,
    payload: RefineDocumentPayload,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        doc = db.fetchone("SELECT * FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
        if not doc:
            raise HTTPException(status_code=404, detail="ไม่พบเอกสาร")
        job = db.fetchone(
            """
            SELECT id, source_type, input_preview, transcript_text, mode, model_name, duration_sec, created_at
            FROM summary_jobs
            WHERE document_id = ? AND user_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (doc_id, user["id"]),
        )
        tpl_row = _load_accessible_template(db, payload.template_id, user["id"]) if payload.template_id else None

    source_text = (payload.source_text or "").strip()
    if not source_text and job:
        source_text = (job.get("transcript_text") or "").strip() or (job.get("input_preview") or "").strip()

    current_text = (doc.get("content_text") or "").strip() or html_to_plain_text(doc.get("content_html") or "")
    if len(current_text) < 5 and not source_text:
        raise HTTPException(status_code=400, detail="เอกสารยังไม่มีเนื้อหาเพียงพอสำหรับปรับปรุง")

    try:
        refined = await refine_document_with_findings(
            doc_title=doc.get("title") or "เอกสาร",
            current_html=doc.get("content_html") or "",
            source_text=source_text,
            missing_points=payload.missing_points,
            warnings=payload.warnings,
            suggestions=payload.suggestions,
            template_html=(tpl_row.get("content_html") if tpl_row else None),
            tone=payload.tone or "human_natural",
            detail_level=payload.detail_level or "deep",
            model=payload.model,
        )
    except Exception as exc:
        log_system_event(user["id"], "doc.refine.failed", 502, details=f"doc_id={doc_id} err={exc}")
        raise HTTPException(status_code=502, detail=f"ไม่สามารถปรับปรุงเอกสารได้: {exc}")

    now = now_str()
    with get_db() as db:
        db.execute(
            """
            UPDATE documents
            SET content_html = ?, content_text = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (refined["content_html"], refined["content_text"], now, doc_id, user["id"]),
        )
        max_row = db.fetchone(
            "SELECT MAX(version_number) AS max_ver FROM document_versions WHERE document_id = ?",
            (doc_id,),
        )
        next_ver = int((max_row or {}).get("max_ver") or 0) + 1
        db.insert(
            """
            INSERT INTO document_versions (document_id, version_number, title, content_html, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (doc_id, next_ver, doc.get("title") or "เอกสาร", refined["content_html"], now),
        )
        updated = db.fetchone("SELECT * FROM documents WHERE id = ?", (doc_id,))

    log_system_event(
        user["id"],
        "doc.refine",
        200,
        ai_latency_ms=refined["ai_latency_ms"],
        details=f"doc_id={doc_id} ver={next_ver} model={refined['model_used']}",
    )
    return {
        "ok": True,
        "document": _serialize_doc(updated, source_job=job),
        "model_used": refined["model_used"],
        "ai_latency_ms": refined["ai_latency_ms"],
    }


@app.get("/api/documents/{doc_id}/versions")
def api_list_versions(
    doc_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        doc = db.fetchone("SELECT id FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
        if not doc:
            raise HTTPException(status_code=404, detail="ไม่พบเอกสาร")
        versions = db.fetchall(
            """
            SELECT id, document_id, version_number, title, content_html, created_at
            FROM document_versions
            WHERE document_id = ?
            ORDER BY version_number DESC, id DESC
            """,
            (doc_id,),
        )
    return {"ok": True, "versions": versions}


@app.post("/api/documents/{doc_id}/versions/{version_id}/restore")
def api_restore_version(
    doc_id: int,
    version_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    now = now_str()
    with get_db() as db:
        doc = db.fetchone("SELECT id FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
        if not doc:
            raise HTTPException(status_code=404, detail="ไม่พบเอกสาร")
        ver = db.fetchone(
            "SELECT * FROM document_versions WHERE id = ? AND document_id = ?",
            (version_id, doc_id),
        )
        if not ver:
            raise HTTPException(status_code=404, detail="ไม่พบเวอร์ชันที่ต้องการกู้คืน")

        restored_title = ver["title"]
        restored_html = ver["content_html"]
        restored_text = html_to_plain_text(restored_html)

        db.execute(
            """
            UPDATE documents
            SET title = ?, content_html = ?, content_text = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (restored_title, restored_html, restored_text, now, doc_id, user["id"]),
        )
        max_row = db.fetchone(
            "SELECT MAX(version_number) AS max_ver FROM document_versions WHERE document_id = ?",
            (doc_id,),
        )
        next_ver = int((max_row or {}).get("max_ver") or 0) + 1
        db.insert(
            """
            INSERT INTO document_versions (document_id, version_number, title, content_html, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (doc_id, next_ver, restored_title, restored_html, now),
        )
        updated = db.fetchone("SELECT * FROM documents WHERE id = ?", (doc_id,))

    return {"ok": True, "document": _serialize_doc(updated)}


# ---------------------------------------------------------------------------
# Share Endpoints (Private Toggle + Public Read-Only API & A4 HTML Page)
# ---------------------------------------------------------------------------
@app.post("/api/documents/{doc_id}/share")
def api_toggle_share(
    doc_id: int,
    payload: SharePayload,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        doc = db.fetchone("SELECT * FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
        if not doc:
            raise HTTPException(status_code=404, detail="ไม่พบเอกสาร")

        token = doc.get("share_token")
        if payload.is_shared and not token:
            token = secrets.token_urlsafe(18)

        expires_at = None
        if payload.is_shared and payload.expires_days:
            expires_at = (now_dt() + timedelta(days=payload.expires_days)).strftime("%Y-%m-%d %H:%M:%S")

        db.execute(
            """
            UPDATE documents
            SET is_shared = ?, share_token = ?, share_expires_at = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (1 if payload.is_shared else 0, token, expires_at, now_str(), doc_id, user["id"]),
        )
        updated = db.fetchone("SELECT * FROM documents WHERE id = ?", (doc_id,))

    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    host = request.headers.get("host") or request.url.netloc
    share_url = f"{proto}://{host}/share/{token}" if (payload.is_shared and token) else ""

    return {
        "ok": True,
        "is_shared": bool(payload.is_shared),
        "share_token": token if payload.is_shared else None,
        "share_url": share_url,
        "share_expires_at": expires_at,
        "document": _serialize_doc(updated),
    }


def _get_valid_shared_doc(token: str) -> dict[str, Any]:
    with get_db() as db:
        row = db.fetchone(
            """
            SELECT d.*, u.display_name AS author_name, u.username AS author_username
            FROM documents d
            LEFT JOIN users u ON u.id = d.user_id
            WHERE d.share_token = ? AND d.is_shared = 1
            """,
            (token,),
        )
    if not row:
        raise HTTPException(status_code=404, detail="ไม่พบเอกสารหรือลิงก์แชร์ถูกปิดการใช้งานแล้ว")

    expires_at = row.get("share_expires_at")
    if expires_at and str(expires_at) < now_str():
        raise HTTPException(status_code=410, detail="ลิงก์แชร์เอกสารนี้หมดอายุแล้ว")
    return row


@app.get("/api/public/share/{token}")
def api_public_share(token: str):
    row = _get_valid_shared_doc(token)
    doc = _serialize_doc(row)
    doc["author"] = row.get("author_name") or row.get("author_username") or "Sarup AI"
    return {"ok": True, "document": doc}


@app.get("/share/{token}/docx")
def api_public_share_docx(token: str):
    row = _get_valid_shared_doc(token)
    title = row.get("title") or "เอกสารจาก Sarup AI"
    orientation = _normalize_orientation(row.get("page_orientation"))
    docx_bytes = html_to_docx_bytes(
        title=title,
        html_str=row.get("content_html") or "",
        page_orientation=orientation,
        branding=get_branding_settings(),
    )
    safe_name = re.sub(r'[\\/:*?"<>|\r\n]+', "_", title).strip()[:80] or "sarup-document"
    encoded_name = quote(f"{safe_name}.docx")
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename=\"document.docx\"; filename*=UTF-8''{encoded_name}"},
    )


@app.get("/share/{token}", response_class=HTMLResponse)
def page_public_share(token: str):
    row = _get_valid_shared_doc(token)
    title = html_lib.escape(row.get("title") or "เอกสารจาก Sarup AI")
    author = html_lib.escape(row.get("author_name") or row.get("author_username") or "Sarup AI")
    updated = html_lib.escape(row.get("updated_at") or "")
    orientation = _normalize_orientation(row.get("page_orientation"))
    body_html = polish_report_structure(row.get("content_html") or "<p></p>")
    safe_token = html_lib.escape(token, quote=True)

    page = f"""<!DOCTYPE html>
<html lang="th" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <title>{title} — Sarup AI</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Prompt:ital,wght@0,300;0,400;0,500;0,600;0,700;1,400;1,600&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="/static/styles.css?v=27" />
  <style>
    html, body {{
      margin: 0;
      padding: 0;
      background: #F1F2F4;
      color: #18181B;
      font-family: 'Prompt', -apple-system, BlinkMacSystemFont, sans-serif;
      overflow-x: hidden;
      min-height: 100vh;
    }}
    .share-shell {{
      width: 100%;
      max-width: 100%;
      padding: 14px 12px 56px;
      box-sizing: border-box;
      display: flex;
      flex-direction: column;
      align-items: center;
    }}
    .share-topbar {{
      width: 100%;
      max-width: 210mm;
      margin: 0 auto 14px;
      padding: 10px 14px;
      background: #FFFFFF;
      border: 1px solid rgba(0, 0, 0, 0.08);
      border-radius: 14px;
      box-shadow: 0 2px 10px rgba(0, 0, 0, 0.04);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      box-sizing: border-box;
    }}
    .share-topbar.landscape {{ max-width: 297mm; }}
    .share-brand-col {{
      display: flex;
      flex-direction: column;
      gap: 2px;
      min-width: 0;
      flex: 1 1 200px;
    }}
    .share-brand-row {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .share-brand {{
      font-weight: 600;
      font-size: 15px;
      color: #18181B;
      text-decoration: none;
    }}
    .share-page-badge {{
      display: inline-flex;
      align-items: center;
      padding: 2px 8px;
      border-radius: 999px;
      background: #ECFDF5;
      color: #047857;
      border: 1px solid #A7F3D0;
      font-size: 11.5px;
      font-weight: 600;
    }}
    .share-meta {{
      font-size: 12px;
      color: #6B7280;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}
    .share-actions {{
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .share-btn {{
      font-family: 'Prompt', sans-serif;
      font-size: 12.5px;
      font-weight: 500;
      border: 1px solid #D4D4D8;
      border-radius: 10px;
      padding: 7px 12px;
      background: #FFFFFF;
      color: #18181B;
      cursor: pointer;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      gap: 5px;
      white-space: nowrap;
    }}
    .share-btn:hover {{ background: #F4F4F5; }}
    .share-btn.primary {{
      background: #18181B;
      color: #FFFFFF;
      border-color: #18181B;
    }}
    .share-btn.primary:hover {{ background: #27272A; }}
    .share-stage {{
      width: 100%;
      max-width: 100%;
      display: flex;
      justify-content: center;
      overflow: hidden;
      padding: 4px 0 24px;
      box-sizing: border-box;
    }}
    #share-continuous {{
      width: min(210mm, 100%);
      max-width: 100%;
      box-sizing: border-box;
    }}
    #share-continuous.landscape {{ width: min(297mm, 100%); }}
    #share-continuous.hidden {{ display: none !important; }}
    #share-source {{ display: none !important; }}
    .share-shell .corp-letterhead {{ cursor: default !important; outline: none !important; }}
    .share-shell .corp-letterhead:hover {{ outline: none !important; }}
    .share-shell .corp-letterhead::after,
    .share-shell .corp-letterhead:hover::after {{ display: none !important; content: none !important; }}
    @media (max-width: 520px) {{
      .share-shell {{ padding: 10px 6px 40px; }}
      .share-topbar {{ padding: 10px 10px; border-radius: 12px; }}
      .share-actions {{ width: 100%; }}
      .share-btn {{ flex: 1 1 auto; justify-content: center; font-size: 12px; padding: 7px 8px; }}
      #share-continuous {{ padding: 18px 14px !important; min-height: auto !important; }}
    }}
    @media print {{
      html, body {{ background: #FFFFFF !important; overflow: visible !important; }}
      .share-shell {{ padding: 0 !important; display: block !important; }}
      .share-topbar {{ display: none !important; }}
      .share-stage {{ padding: 0 !important; display: block !important; overflow: visible !important; }}
      #share-continuous {{ display: none !important; }}
    }}
  </style>
</head>
<body>
  <div class="share-shell">
    <header class="share-topbar {orientation}">
      <div class="share-brand-col">
        <div class="share-brand-row">
          <a class="share-brand" href="/">Sarup AI</a>
          <span class="share-page-badge" id="share-page-count">กำลังจัดหน้า A4...</span>
        </div>
        <div class="share-meta">โดย {author} · อัปเดตล่าสุด {updated} (+07)</div>
      </div>
      <div class="share-actions">
        <button type="button" class="share-btn" id="btn-share-mode">อ่านต่อเนื่อง</button>
        <a class="share-btn" href="/share/{safe_token}/docx">Word (.DOCX)</a>
        <button type="button" class="share-btn primary" id="btn-share-print">พิมพ์ / บันทึก PDF</button>
      </div>
    </header>

    <main class="share-stage" id="share-stage">
      <div id="a4-pages" class="a4-pages">
        <div id="a4-pages-scaler" class="a4-pages-scaler"></div>
      </div>
      <article id="share-continuous" class="a4-paper share-paper {orientation} hidden">
        <div class="a4-editor">{body_html}</div>
      </article>
      <template id="share-source">{body_html}</template>
    </main>
  </div>

  <script src="/static/a4-pager.js?v=27"></script>
  <script>
    (function () {{
      const orient = "{orientation}";
      const pagesWrap = document.getElementById("a4-pages");
      const scaler = document.getElementById("a4-pages-scaler");
      const stage = document.getElementById("share-stage");
      const cont = document.getElementById("share-continuous");
      const badge = document.getElementById("share-page-count");
      const modeBtn = document.getElementById("btn-share-mode");
      const printBtn = document.getElementById("btn-share-print");
      const srcTpl = document.getElementById("share-source");
      const rawHtml = srcTpl ? srcTpl.innerHTML : "";
      let pageView = true;

      function renderPages() {{
        if (!window.SarupA4Pager) return 0;
        scaler.style.transform = "";
        const n = window.SarupA4Pager.paginateHtml(rawHtml, scaler, orient, {{ editable: false }});
        if (n > 0) {{
          window.SarupA4Pager.fitPagesToStage(pagesWrap, scaler, stage);
          if (badge) badge.textContent = n + " หน้า A4";
        }}
        return n;
      }}

      function setMode(isPageView) {{
        pageView = Boolean(isPageView);
        pagesWrap.classList.toggle("hidden", !pageView);
        cont.classList.toggle("hidden", pageView);
        if (modeBtn) modeBtn.textContent = pageView ? "อ่านต่อเนื่อง" : "มุมมองหน้า A4";
        if (pageView) renderPages();
      }}

      modeBtn?.addEventListener("click", () => setMode(!pageView));
      printBtn?.addEventListener("click", () => {{
        const wasPage = pageView;
        if (!wasPage) setMode(true);
        else renderPages();
        window.SarupA4Pager.printPaginatedSheets(orient, null, () => {{
          if (!wasPage) setMode(false);
          else window.SarupA4Pager.fitPagesToStage(pagesWrap, scaler, stage);
        }});
      }});

      let resizeTimer = null;
      const onResize = () => {{
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(() => {{
          if (pageView) window.SarupA4Pager.fitPagesToStage(pagesWrap, scaler, stage);
        }}, 80);
      }};
      window.addEventListener("resize", onResize);
      window.addEventListener("orientationchange", () => setTimeout(() => {{ if (pageView) renderPages(); }}, 200));

      async function boot() {{
        if (document.fonts && document.fonts.ready) {{
          try {{ await document.fonts.ready; }} catch (_) {{}}
        }}
        renderPages();
        // Re-paginate once images (e.g. corporate logo) finish loading so heights are exact
        const imgs = Array.from(scaler.querySelectorAll("img"));
        const pending = imgs.filter((img) => !img.complete);
        if (pending.length) {{
          await Promise.all(pending.map((img) => new Promise((r) => {{ img.onload = r; img.onerror = r; }})));
          renderPages();
        }}
      }}
      boot();
    }})();
  </script>
</body>
</html>"""
    return HTMLResponse(content=page)


# ---------------------------------------------------------------------------
# Export Endpoints (.docx & .md)
# ---------------------------------------------------------------------------
@app.get("/api/documents/{doc_id}/export/docx")
def api_export_docx(
    doc_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        doc = db.fetchone("SELECT * FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
    if not doc:
        raise HTTPException(status_code=404, detail="ไม่พบเอกสาร")

    docx_bytes = html_to_docx_bytes(
        doc.get("title") or "Sarup Document",
        doc.get("content_html") or "",
        page_orientation=doc.get("page_orientation") or "portrait",
        branding=get_branding_settings(),
    )
    filename = _safe_filename(doc.get("title") or "document", "docx")
    log_system_event(user["id"], "doc.export.docx", 200, details=f"doc_id={doc_id}")
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


@app.get("/api/documents/{doc_id}/export/md")
@app.get("/api/documents/{doc_id}/export/markdown")
def api_export_md(
    doc_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        doc = db.fetchone("SELECT * FROM documents WHERE id = ? AND user_id = ?", (doc_id, user["id"]))
    if not doc:
        raise HTTPException(status_code=404, detail="ไม่พบเอกสาร")

    md_text = html_to_markdown(doc.get("content_html") or "")
    filename = _safe_filename(doc.get("title") or "document", "md")
    log_system_event(user["id"], "doc.export.md", 200, details=f"doc_id={doc_id}")
    return Response(
        content=md_text.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


# ---------------------------------------------------------------------------
# Templates Endpoints (List, Create, Upload Reference File, Delete)
# ---------------------------------------------------------------------------
@app.get("/api/templates")
def api_list_templates(user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as db:
        rows = db.fetchall(
            """
            SELECT id, name, category, description, content_html, is_global, created_by, created_at
            FROM templates
            WHERE is_global = 1 OR created_by = ?
            ORDER BY is_global DESC, id ASC
            """,
            (user["id"],),
        )

    def _template_sort_key(r: dict[str, Any]) -> tuple[int, int, int]:
        name = str(r.get("name") or "")
        if name.startswith("บันทึกข้อความองค์กร (Poonphol Group"):
            rank = 0
        elif name.startswith("รายงานสรุปการประชุมและผลการดำเนินงาน (Poonphol Group"):
            rank = 1
        elif bool(r.get("is_global", 0)):
            rank = 2
        else:
            rank = 3
        return (rank, 0 if bool(r.get("is_global", 0)) else 1, int(r.get("id") or 0))

    rows.sort(key=_template_sort_key)
    branding = get_branding_settings()
    for idx, r in enumerate(rows):
        r["is_global"] = bool(r.get("is_global", 0))
        r["is_primary"] = (idx == 0 and str(r.get("name") or "").startswith("บันทึกข้อความองค์กร (Poonphol Group"))
        if is_poonphol_template(r.get("name"), r.get("content_html")):
            r["content_html"] = apply_branding_to_corporate_html(r.get("content_html") or "", branding=branding)
    return {"ok": True, "templates": rows, "date_th": now_thai_date_str(), "branding": branding}


@app.post("/api/templates")
def api_create_template(
    payload: TemplateCreatePayload,
    user: dict[str, Any] = Depends(get_current_user),
):
    is_global = 1 if (payload.is_global and user.get("role") == "admin") else 0
    now = now_str()
    with get_db() as db:
        tid = db.insert(
            """
            INSERT INTO templates (name, category, description, content_html, is_global, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name.strip(),
                payload.category.strip() or "General",
                payload.description.strip(),
                payload.content_html,
                is_global,
                user["id"],
                now,
            ),
        )
        tpl = db.fetchone("SELECT * FROM templates WHERE id = ?", (tid,))
    tpl["is_global"] = bool(tpl.get("is_global", 0))
    return {"ok": True, "template": tpl}


@app.post("/api/templates/from-file")
async def api_create_template_from_file(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    form = await request.form()
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(status_code=400, detail="กรุณาอัปโหลดไฟล์เอกสารตัวอย่าง (.docx, .pdf, .txt, .md)")

    filename = getattr(upload, "filename", "") or "template.docx"
    saved_tpl_file = await _persist_upload_stream(upload, user["id"], file_type="template", max_bytes=MAX_UPLOAD_BYTES)
    data = Path(saved_tpl_file["path"]).read_bytes()

    try:
        content_html = extract_template_html_from_upload(filename, data)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"ไม่สามารถแปลงไฟล์เป็นเทมเพลตได้: {exc}")

    name = str(form.get("name") or "").strip() or Path(filename).stem
    category = str(form.get("category") or "Custom").strip() or "Custom"
    description = str(form.get("description") or "").strip() or f"สร้างจากไฟล์ตัวอย่าง {filename}"
    raw_global = str(form.get("is_global") or "false").strip().lower()
    is_global = 1 if (raw_global in ("1", "true", "yes", "on") and user.get("role") == "admin") else 0
    now = now_str()

    with get_db() as db:
        tid = db.insert(
            """
            INSERT INTO templates (name, category, description, content_html, is_global, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (name[:255], category[:64], description[:1000], content_html, is_global, user["id"], now),
        )
        tpl = db.fetchone("SELECT * FROM templates WHERE id = ?", (tid,))

    tpl["is_global"] = bool(tpl.get("is_global", 0))
    log_system_event(user["id"], "template.from_file", 200, details=f"tpl_id={tid} file={filename}")
    return {"ok": True, "template": tpl}


@app.delete("/api/templates/{template_id}")
def api_delete_template(
    template_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        tpl = db.fetchone("SELECT * FROM templates WHERE id = ?", (template_id,))
        if not tpl:
            raise HTTPException(status_code=404, detail="ไม่พบเทมเพลต")
        if bool(tpl.get("is_global", 0)) and user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="ไม่สามารถลบเทมเพลตมาตรฐานของระบบได้")
        if user.get("role") != "admin" and tpl.get("created_by") != user["id"]:
            raise HTTPException(status_code=403, detail="คุณไม่มีสิทธิ์ลบเทมเพลตนี้")
        db.execute("DELETE FROM templates WHERE id = ?", (template_id,))
    return {"ok": True}


# ---------------------------------------------------------------------------
# Admin Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/admin/overview")
def api_admin_overview(_admin: dict[str, Any] = Depends(require_admin)):
    with get_db() as db:
        total_users = (db.fetchone("SELECT COUNT(*) AS c FROM users") or {}).get("c", 0)
        total_docs = (db.fetchone("SELECT COUNT(*) AS c FROM documents") or {}).get("c", 0)
        shared_docs = (db.fetchone("SELECT COUNT(*) AS c FROM documents WHERE is_shared = 1") or {}).get("c", 0)
        total_jobs = (db.fetchone("SELECT COUNT(*) AS c FROM summary_jobs") or {}).get("c", 0)
        total_templates = (db.fetchone("SELECT COUNT(*) AS c FROM templates") or {}).get("c", 0)
        avg_lat_row = db.fetchone("SELECT AVG(ai_latency_ms) AS avg_ms FROM system_logs WHERE ai_latency_ms IS NOT NULL")
        avg_latency = (
            round(float(avg_lat_row["avg_ms"]), 1)
            if (avg_lat_row and avg_lat_row.get("avg_ms") is not None)
            else 0.0
        )

        recent_jobs = db.fetchall(
            """
            SELECT j.id, j.user_id, u.username, j.document_id, j.source_type, j.mode,
                   j.model_name, j.status, j.duration_sec, j.error_msg, j.created_at
            FROM summary_jobs j
            LEFT JOIN users u ON u.id = j.user_id
            ORDER BY j.id DESC
            LIMIT 30
            """
        )
        recent_logs = db.fetchall(
            """
            SELECT l.id, l.user_id, u.username, l.action, l.ai_latency_ms, l.status_code, l.details, l.created_at
            FROM system_logs l
            LEFT JOIN users u ON u.id = l.user_id
            ORDER BY l.id DESC
            LIMIT 50
            """
        )

    return {
        "ok": True,
        "stats": {
            "total_users": int(total_users or 0),
            "total_documents": int(total_docs or 0),
            "shared_documents": int(shared_docs or 0),
            "total_summary_jobs": int(total_jobs or 0),
            "total_templates": int(total_templates or 0),
            "avg_ai_latency_ms": avg_latency,
        },
        "recent_jobs": recent_jobs,
        "recent_logs": recent_logs,
    }


@app.get("/api/admin/users")
def api_admin_users(_admin: dict[str, Any] = Depends(require_admin)):
    with get_db() as db:
        rows = db.fetchall(
            """
            SELECT u.id, u.username, u.email, u.display_name, u.role, u.is_active, u.created_at, u.updated_at,
                   (SELECT COUNT(*) FROM documents d WHERE d.user_id = u.id) AS doc_count,
                   (SELECT COUNT(*) FROM summary_jobs j WHERE j.user_id = u.id) AS job_count
            FROM users u
            ORDER BY u.id ASC
            """
        )
    for r in rows:
        r["is_active"] = bool(r.get("is_active", 1))
    return {"ok": True, "users": rows}


@app.patch("/api/admin/users/{user_id}")
def api_admin_patch_user(
    user_id: int,
    payload: AdminUserPatchPayload,
    admin: dict[str, Any] = Depends(require_admin),
):
    with get_db() as db:
        target = db.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))
        if not target:
            raise HTTPException(status_code=404, detail="ไม่พบผู้ใช้งาน")

        role = payload.role.strip().lower() if payload.role else target["role"]
        if role not in ("user", "admin"):
            raise HTTPException(status_code=400, detail="role ต้องเป็น user หรือ admin")
        is_active = (1 if payload.is_active else 0) if payload.is_active is not None else target["is_active"]
        display_name = payload.display_name.strip() if payload.display_name is not None else target["display_name"]
        pw_hash = hash_password(payload.new_password) if payload.new_password else target["password_hash"]

        if user_id == admin["id"] and (not is_active or role != "admin"):
            raise HTTPException(status_code=400, detail="ไม่สามารถระงับหรือลดสิทธิ์บัญชีผู้ดูแลของตนเองได้")

        db.execute(
            """
            UPDATE users
            SET role = ?, is_active = ?, display_name = ?, password_hash = ?, updated_at = ?
            WHERE id = ?
            """,
            (role, is_active, display_name, pw_hash, now_str(), user_id),
        )
        updated = db.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))

    log_system_event(
        admin["id"],
        "admin.user.update",
        200,
        details=f"target_user_id={user_id} role={role} active={is_active}",
    )
    return {"ok": True, "user": _serialize_user(updated)}


def _mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 10:
        return "***"
    return f"{key[:6]}...{key[-4:]}"


@app.get("/api/admin/settings")
def api_admin_get_settings(_admin: dict[str, Any] = Depends(require_admin)):
    cfg = get_effective_ai_config()
    raw_settings = get_all_settings()
    return {
        "ok": True,
        "settings": {
            "ai_base_url": cfg["base_url"],
            "ai_api_key_masked": _mask_key(cfg["api_key"]),
            "has_ai_api_key": bool(cfg["api_key"]),
            "ai_model": cfg["model"],
            "ai_provider": cfg["ai_provider"],
            "groq_api_key_masked": _mask_key(cfg["groq_api_key"]),
            "has_groq_api_key": bool(cfg["groq_api_key"]),
            "groq_llm_model": cfg["groq_llm_model"],
            "groq_whisper_model": cfg["groq_whisper_model"],
            "whisper_engine": cfg["whisper_engine"],
            "web_enrich_default": str(get_all_settings().get("web_enrich_default", "0")).lower() in ("1", "true", "yes", "on"),
            "prompt_executive": cfg["prompt_executive"],
            "prompt_bullets": cfg["prompt_bullets"],
            "prompt_meeting": cfg["prompt_meeting"],
            "prompt_custom": cfg["prompt_custom"],
            "raw_keys": list(raw_settings.keys()),
        },
    }


@app.patch("/api/admin/settings")
def api_admin_patch_settings(
    payload: AdminSettingsPatchPayload,
    admin: dict[str, Any] = Depends(require_admin),
):
    updates = {
        "ai_base_url": payload.ai_base_url,
        "ai_api_key": payload.ai_api_key,
        "ai_model": payload.ai_model,
        "ai_provider": payload.ai_provider,
        "groq_api_key": payload.groq_api_key,
        "groq_llm_model": payload.groq_llm_model,
        "groq_whisper_model": payload.groq_whisper_model,
        "whisper_engine": payload.whisper_engine,
        "web_enrich_default": ("1" if payload.web_enrich_default else "0") if payload.web_enrich_default is not None else None,
        "prompt_executive": payload.prompt_executive,
        "prompt_bullets": payload.prompt_bullets,
        "prompt_meeting": payload.prompt_meeting,
        "prompt_custom": payload.prompt_custom,
    }
    changed: list[str] = []
    for k, v in updates.items():
        if v is not None:
            val = v.strip()
            if k == "ai_base_url":
                val = val.rstrip("/")
            if k in ("ai_api_key", "groq_api_key") and val == "":
                continue
            if k == "ai_provider" and val.lower() not in ("ai_gateway", "groq"):
                continue
            if k == "whisper_engine" and val.lower() not in ("auto", "groq", "ai_gateway", "local"):
                continue
            set_setting(k, val)
            changed.append(k)

    log_system_event(admin["id"], "admin.settings.update", 200, details=f"updated={','.join(changed)}")
    cfg = get_effective_ai_config()
    return {
        "ok": True,
        "updated": changed,
        "settings": {
            "ai_base_url": cfg["base_url"],
            "ai_api_key_masked": _mask_key(cfg["api_key"]),
            "has_ai_api_key": bool(cfg["api_key"]),
            "ai_model": cfg["model"],
            "ai_provider": cfg["ai_provider"],
            "groq_api_key_masked": _mask_key(cfg["groq_api_key"]),
            "has_groq_api_key": bool(cfg["groq_api_key"]),
            "groq_llm_model": cfg["groq_llm_model"],
            "groq_whisper_model": cfg["groq_whisper_model"],
            "whisper_engine": cfg["whisper_engine"],
            "web_enrich_default": str(get_all_settings().get("web_enrich_default", "0")).lower() in ("1", "true", "yes", "on"),
            "prompt_executive": cfg["prompt_executive"],
            "prompt_bullets": cfg["prompt_bullets"],
            "prompt_meeting": cfg["prompt_meeting"],
            "prompt_custom": cfg["prompt_custom"],
        },
    }


@app.post("/api/admin/test-groq")
async def api_admin_test_groq(
    payload: Optional[TestGroqPayload] = Body(default=None),
    _admin: dict[str, Any] = Depends(require_admin),
):
    import httpx as _httpx

    cfg = get_effective_ai_config()
    api_key = ((payload.groq_api_key if payload else None) or "").strip() or cfg["groq_api_key"]
    llm_model = ((payload.groq_llm_model if payload else None) or "").strip() or cfg["groq_llm_model"]
    if not api_key:
        raise HTTPException(status_code=400, detail="ยังไม่ได้ระบุ Groq API Key (gsk_...)")

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    t0 = time.perf_counter()
    try:
        async with _httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
            m_resp = await client.get(f"{GROQ_API_BASE}/models", headers=headers)
            if m_resp.status_code >= 400:
                raise HTTPException(status_code=400, detail=f"Groq /models HTTP {m_resp.status_code}: {m_resp.text[:250]}")
            m_data = (m_resp.json() or {}).get("data") or []
            all_models = [str(m.get("id")) for m in m_data if isinstance(m, dict) and m.get("id")]
            whisper_models = [m for m in all_models if "whisper" in m.lower()]
            llm_models = [m for m in all_models if "whisper" not in m.lower() and "guard" not in m.lower()]

            c_resp = await client.post(
                f"{GROQ_API_BASE}/chat/completions",
                headers=headers,
                json={
                    "model": llm_model,
                    "messages": [{"role": "user", "content": "ตอบสั้นๆ เป็นภาษาไทยว่า: เชื่อมต่อ Groq สำเร็จ"}],
                    "max_tokens": 40,
                    "temperature": 0.1,
                },
            )
            if c_resp.status_code >= 400:
                raise HTTPException(status_code=400, detail=f"Groq Chat HTTP {c_resp.status_code}: {c_resp.text[:250]}")
            c_body = c_resp.json() or {}
            reply = str((((c_body.get("choices") or [{}])[0].get("message") or {}).get("content") or "")).strip()
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "ok": True,
            "models_count": len(all_models),
            "whisper_models": whisper_models,
            "llm_models": llm_models[:20],
            "model_tested": llm_model,
            "latency_ms": latency_ms,
            "reply": reply,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"เชื่อมต่อ Groq ไม่สำเร็จ: {exc}")


# ---------------------------------------------------------------------------
# Uploaded Files Storage Manager (List / Download / Delete / Bulk Delete)
# ---------------------------------------------------------------------------
def _safe_upload_path(stored_name: str) -> Path:
    base = _ensure_uploads_dir().resolve()
    target = (base / Path(stored_name).name).resolve()
    target.relative_to(base)
    return target


@app.get("/api/uploads")
def api_list_uploads(
    file_type: str = Query("", max_length=32),
    scope: str = Query("auto", max_length=16),
    user: dict[str, Any] = Depends(get_current_user),
):
    is_admin = user.get("role") == "admin"
    show_all = is_admin and scope != "mine"
    ft = (file_type or "").strip().lower()

    where_clauses: list[str] = []
    params: list[Any] = []
    if not show_all:
        where_clauses.append("uf.user_id = ?")
        params.append(user["id"])
    if ft in ("audio", "document", "template"):
        where_clauses.append("uf.file_type = ?")
        params.append(ft)

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    with get_db() as db:
        rows = db.fetchall(
            f"""
            SELECT uf.*, u.username AS owner_username, d.title AS document_title
            FROM uploaded_files uf
            LEFT JOIN users u ON u.id = uf.user_id
            LEFT JOIN documents d ON d.id = uf.document_id
            {where_sql}
            ORDER BY uf.id DESC
            LIMIT 300
            """,
            tuple(params),
        )

    files_out: list[dict[str, Any]] = []
    total_bytes = 0
    for r in rows:
        item = dict(r)
        try:
            p = _safe_upload_path(item.get("stored_name") or "")
            exists = p.is_file()
            actual_size = p.stat().st_size if exists else int(item.get("size_bytes") or 0)
        except Exception:
            exists = False
            actual_size = int(item.get("size_bytes") or 0)
        item["exists_on_disk"] = exists
        item["size_bytes"] = actual_size
        if exists:
            total_bytes += actual_size
        files_out.append(item)

    disk_free = 0
    disk_total = 0
    try:
        usage = shutil.disk_usage(str(_ensure_uploads_dir()))
        disk_free = int(usage.free)
        disk_total = int(usage.total)
    except OSError:
        pass

    return {
        "ok": True,
        "files": files_out,
        "total_count": len(files_out),
        "total_bytes": total_bytes,
        "disk_free_bytes": disk_free,
        "disk_total_bytes": disk_total,
    }


@app.get("/api/uploads/{upload_id}/download")
def api_download_upload(
    upload_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        row = db.fetchone("SELECT * FROM uploaded_files WHERE id = ?", (upload_id,))
    if not row:
        raise HTTPException(status_code=404, detail="ไม่พบไฟล์ที่ต้องการ")
    if row["user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="ไม่มีสิทธิ์เข้าถึงไฟล์นี้")

    target = _safe_upload_path(row["stored_name"])
    if not target.is_file():
        raise HTTPException(status_code=404, detail="ไฟล์ถูกลบออกจากดิสก์แล้ว")

    orig_name = row.get("original_name") or target.name
    return FileResponse(
        str(target),
        media_type=row.get("mime_type") or "application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(orig_name)}",
        },
    )


@app.delete("/api/uploads/{upload_id}")
def api_delete_upload(
    upload_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    with get_db() as db:
        row = db.fetchone("SELECT * FROM uploaded_files WHERE id = ?", (upload_id,))
        if not row:
            raise HTTPException(status_code=404, detail="ไม่พบไฟล์ที่ต้องการลบ")
        if row["user_id"] != user["id"] and user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="ไม่มีสิทธิ์ลบไฟล์นี้")

        freed = 0
        try:
            target = _safe_upload_path(row["stored_name"])
            if target.is_file():
                freed = target.stat().st_size
                target.unlink()
        except Exception:
            pass

        db.execute("DELETE FROM uploaded_files WHERE id = ?", (upload_id,))

    log_system_event(
        user["id"],
        "uploads.delete",
        200,
        details=f"id={upload_id} file={row.get('original_name')} freed={freed}",
    )
    return {"ok": True, "deleted_id": upload_id, "freed_bytes": freed}


@app.post("/api/uploads/bulk-delete")
def api_bulk_delete_uploads(
    payload: dict[str, Any] = Body(default={}),
    user: dict[str, Any] = Depends(get_current_user),
):
    is_admin = user.get("role") == "admin"
    delete_all = bool(payload.get("all"))
    raw_ids = payload.get("ids") or []
    ids: list[int] = []
    if isinstance(raw_ids, list):
        for x in raw_ids:
            try:
                ids.append(int(x))
            except (TypeError, ValueError):
                pass

    if not delete_all and not ids:
        raise HTTPException(status_code=400, detail="กรุณาเลือกไฟล์ที่ต้องการลบ")

    deleted_count = 0
    freed_bytes = 0
    with get_db() as db:
        if delete_all:
            if is_admin:
                rows = db.fetchall("SELECT * FROM uploaded_files")
            else:
                rows = db.fetchall("SELECT * FROM uploaded_files WHERE user_id = ?", (user["id"],))
        else:
            placeholders = ",".join(["?"] * len(ids))
            if is_admin:
                rows = db.fetchall(f"SELECT * FROM uploaded_files WHERE id IN ({placeholders})", tuple(ids))
            else:
                rows = db.fetchall(
                    f"SELECT * FROM uploaded_files WHERE user_id = ? AND id IN ({placeholders})",
                    tuple([user["id"], *ids]),
                )

        for r in rows:
            try:
                target = _safe_upload_path(r["stored_name"])
                if target.is_file():
                    freed_bytes += target.stat().st_size
                    target.unlink()
            except Exception:
                pass
            db.execute("DELETE FROM uploaded_files WHERE id = ?", (r["id"],))
            deleted_count += 1

    log_system_event(
        user["id"],
        "uploads.bulk_delete",
        200,
        details=f"deleted={deleted_count} freed={freed_bytes} all={delete_all}",
    )
    return {"ok": True, "deleted_count": deleted_count, "freed_bytes": freed_bytes}


# ---------------------------------------------------------------------------
# Live AI LLM Diagnostic Test & Background Process Engine (v3.4)
# ---------------------------------------------------------------------------
_BG_TASKS: set[asyncio.Task[Any]] = set()
_ACTIVE_JOB_TASKS: dict[str, asyncio.Task[Any]] = {}
_CANCELLED_JOBS: set[str] = set()


def _serialize_bg_job(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    try:
        out["steps"] = json.loads(out.get("steps_json") or "[]")
    except Exception:
        out["steps"] = []
    try:
        out["result"] = json.loads(out.get("result_json") or "null")
    except Exception:
        out["result"] = None
    out.pop("steps_json", None)
    out.pop("result_json", None)
    return out


def _create_bg_job(
    user_id: int,
    job_type: str,
    title: str,
    step_labels: list[str],
) -> dict[str, Any]:
    job_id = str(uuid.uuid4())
    now = now_str()
    steps = [
        {"step": i + 1, "label": lbl, "status": "running" if i == 0 else "pending", "detail": ""}
        for i, lbl in enumerate(step_labels)
    ]
    with get_db() as db:
        db.execute(
            """
            INSERT INTO background_jobs
                (id, user_id, job_type, title, status, step_index, total_steps, step_label, progress_pct, steps_json, result_json, error_msg, document_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'running', 1, ?, ?, 10, ?, NULL, '', NULL, ?, ?)
            """,
            (
                job_id,
                user_id,
                job_type,
                (title or "งานประมวลผลเบื้องหลัง")[:500],
                len(step_labels),
                step_labels[0] if step_labels else "",
                json.dumps(steps, ensure_ascii=False),
                now,
                now,
            ),
        )
        row = db.fetchone("SELECT * FROM background_jobs WHERE id = ?", (job_id,))
    return _serialize_bg_job(row)


def _update_bg_job(
    job_id: str,
    *,
    status: str = "running",
    step_index: int = 1,
    progress_pct: int = 10,
    step_label: Optional[str] = None,
    step_detail: str = "",
    result: Any = None,
    error_msg: str = "",
    document_id: Optional[int] = None,
) -> None:
    now = now_str()
    with get_db() as db:
        row = db.fetchone("SELECT * FROM background_jobs WHERE id = ?", (job_id,))
        if not row:
            return
        try:
            steps = json.loads(row.get("steps_json") or "[]")
        except Exception:
            steps = []

        for s in steps:
            idx = int(s.get("step") or 0)
            if status == "completed":
                s["status"] = "done"
                if idx == step_index and step_detail:
                    s["detail"] = step_detail
            elif status in ("failed", "cancelled"):
                if idx < step_index:
                    s["status"] = "done"
                elif idx == step_index:
                    s["status"] = "error"
                    s["detail"] = (error_msg or "ถูกยกเลิกโดยผู้ใช้")[:200]
            else:
                if idx < step_index:
                    s["status"] = "done"
                elif idx == step_index:
                    s["status"] = "running"
                    if step_detail:
                        s["detail"] = step_detail
                else:
                    s["status"] = "pending"

        lbl = step_label
        if lbl is None and 1 <= step_index <= len(steps):
            lbl = steps[step_index - 1].get("label", "")

        db.execute(
            """
            UPDATE background_jobs
            SET status = ?, step_index = ?, step_label = ?, progress_pct = ?,
                steps_json = ?, result_json = COALESCE(?, result_json),
                error_msg = ?, document_id = COALESCE(?, document_id), updated_at = ?
            WHERE id = ?
            """,
            (
                status,
                step_index,
                (lbl or "")[:255],
                max(0, min(100, int(progress_pct))),
                json.dumps(steps, ensure_ascii=False),
                json.dumps(result, ensure_ascii=False) if result is not None else None,
                (error_msg or "")[:2000],
                document_id,
                now,
                job_id,
            ),
        )


def _spawn_bg_task(job_id: str, coro: Any) -> None:
    task = asyncio.create_task(coro)
    _BG_TASKS.add(task)
    _ACTIVE_JOB_TASKS[job_id] = task

    def _cleanup(t: asyncio.Task[Any]) -> None:
        _BG_TASKS.discard(t)
        if _ACTIVE_JOB_TASKS.get(job_id) is t:
            _ACTIVE_JOB_TASKS.pop(job_id, None)
        _CANCELLED_JOBS.discard(job_id)

    task.add_done_callback(_cleanup)


async def _run_bg_transcribe_job(
    job_id: str,
    user_id: int,
    file_path: str,
    filename: str,
    language: str,
) -> None:
    t0 = time.perf_counter()
    try:
        def _cb(msg: str) -> None:
            if job_id not in _CANCELLED_JOBS:
                _update_bg_job(job_id, status="running", step_index=2, progress_pct=48, step_detail=msg)

        _update_bg_job(
            job_id,
            status="running",
            step_index=2,
            progress_pct=35,
            step_detail=f"กำลังส่งไฟล์ {filename} ไปถอดเสียงผ่าน ai.nutthawut.dev (Colab GPU)...",
        )
        result = await transcribe_audio_path_async(file_path, filename, language=language, job_id=job_id, progress_cb=_cb)
        if job_id in _CANCELLED_JOBS:
            return
        # AI proofreading pass: fix clearly misheard words from context, mark unclear parts with (?)
        raw_transcript = result.get("transcript") or ""
        if raw_transcript.strip():
            _update_bg_job(
                job_id, status="running", step_index=2, progress_pct=82,
                step_detail="AI กำลังตรวจแก้คำที่ถอดเสียงผิดจากบริบท (คงเวลา [MM:SS] เดิม)...",
                result={"transcript_preview": raw_transcript[:4000], "transcript_length": len(raw_transcript)},
            )

            def _pcb(msg: str, frac: float) -> None:
                if job_id not in _CANCELLED_JOBS:
                    _update_bg_job(job_id, status="running", step_index=2, progress_pct=int(82 + 15 * frac), step_detail=msg)

            try:
                pol = await polish_transcript(raw_transcript, progress_cb=_pcb)
                if pol.get("polished"):
                    result["transcript_raw"] = raw_transcript
                    result["transcript"] = pol["transcript"]
                    result["polish"] = {"blocks": pol["blocks"], "fixed_blocks": pol["fixed_blocks"]}
            except Exception:
                pass
        if job_id in _CANCELLED_JOBS:
            return
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        eng = result.get("engine") or "Whisper"
        log_system_event(
            user_id,
            "audio.transcribe.bg",
            200,
            ai_latency_ms=elapsed_ms,
            details=f"job={job_id} engine={eng} file={filename} lang={result['language']} dur={result['duration_sec']}s",
        )
        _update_bg_job(
            job_id,
            status="completed",
            step_index=3,
            progress_pct=100,
            step_label="ถอดเสียงสำเร็จพร้อมตรวจสอบข้อความ",
            step_detail=f"{eng} · ภาษา {result['language']} · ยาว {round(result['duration_sec'])} วิ ({round(elapsed_ms / 1000, 1)} วิ)",
            result={**result, "elapsed_ms": elapsed_ms},
        )
    except asyncio.CancelledError:
        _update_bg_job(
            job_id,
            status="cancelled",
            step_index=2,
            progress_pct=48,
            step_label="ยกเลิกงานแล้ว (Killed)",
            error_msg="ผู้ใช้สั่งหยุดกระบวนการ (Kill Process)",
        )
        raise
    except Exception as exc:
        if job_id in _CANCELLED_JOBS:
            return
        log_system_event(user_id, "audio.transcribe.bg.failed", 500, details=f"job={job_id} err={exc}")
        _update_bg_job(
            job_id,
            status="failed",
            step_index=2,
            progress_pct=48,
            step_label="ถอดเสียงไม่สำเร็จ",
            error_msg=str(exc),
        )


async def _run_bg_summarize_job(
    job_id: str,
    user: dict[str, Any],
    params: dict[str, Any],
) -> None:
    t_start = time.perf_counter()
    source_type = params["source_type"]
    mode = params["mode"]
    detail_level = params["detail_level"]
    tone = params["tone"]
    language = params["language"]
    text_input = params["text_input"]
    url_input = params["url_input"]
    transcript_input = params["transcript_input"]
    custom_prompt = params["custom_prompt"]
    title_input = params["title_input"]
    folder_id = params["folder_id"]
    template_id = params["template_id"]
    model_override = params["model_override"]
    uploaded_filename = params["uploaded_filename"]
    uploaded_path = params["uploaded_path"]
    uploaded_file_record_id = params["uploaded_file_record_id"]
    ppg_context_mode = bool(params.get("ppg_context_mode"))
    web_enrich = bool(params.get("web_enrich"))

    current_step = 2
    try:
        # Step 2: Extract source text or transcribe audio
        step2_detail = (
            f"กำลังแปลงและถอดเสียง {uploaded_filename} ด้วย Whisper..."
            if (source_type == "audio" and uploaded_path)
            else f"กำลังดึงเนื้อหาจาก {uploaded_filename or url_input or 'ต้นฉบับ'}..."
        )
        _update_bg_job(job_id, status="running", step_index=2, progress_pct=30, step_detail=step2_detail)

        extracted_text = ""
        fallback_title = title_input
        transcript_meta: Optional[dict[str, Any]] = None

        if source_type == "text":
            extracted_text = text_input or transcript_input
            if not extracted_text:
                raise ValueError("กรุณาวางข้อความที่ต้องการสรุป")
            if not fallback_title:
                fallback_title = "บทสรุปจากข้อความ"
        elif source_type == "file":
            if not uploaded_path or not uploaded_filename:
                raise ValueError("กรุณาอัปโหลดไฟล์ (.pdf, .docx, .txt, .md)")
            raw_bytes = await asyncio.to_thread(Path(uploaded_path).read_bytes)
            extracted_text = await asyncio.to_thread(extract_text_from_upload, uploaded_filename, raw_bytes)
            if not extracted_text:
                raise ValueError("ไม่สามารถดึงข้อความจากไฟล์นี้ได้ (ไฟล์อาจว่างหรือเป็นภาพสแกน)")
            if not fallback_title:
                fallback_title = f"สรุปไฟล์: {Path(uploaded_filename).stem}"
        elif source_type == "url":
            if not url_input:
                raise ValueError("กรุณาระบุ URL ที่ต้องการสรุป")
            extracted_text, page_title = await extract_text_from_url(url_input)
            if not extracted_text:
                raise ValueError("ไม่พบเนื้อหาข้อความที่สามารถสรุปได้จาก URL นี้")
            if not fallback_title:
                fallback_title = f"สรุปเว็บ: {page_title}" if page_title else "สรุปเนื้อหาจากเว็บไซต์"
        elif source_type == "audio":
            if uploaded_path and uploaded_filename:
                def _audio_cb(msg: str) -> None:
                    if job_id not in _CANCELLED_JOBS:
                        _update_bg_job(job_id, status="running", step_index=2, progress_pct=42, step_detail=msg)

                tr = await transcribe_audio_path_async(
                    uploaded_path, uploaded_filename, language=language, job_id=job_id, progress_cb=_audio_cb
                )
                extracted_text = tr["transcript"]
                transcript_meta = {
                    "language": tr["language"],
                    "duration_sec": tr["duration_sec"],
                    "segments_count": len(tr["segments"]),
                    "engine": tr.get("engine") or "Whisper",
                }
                if not extracted_text:
                    raise ValueError("ไม่พบเสียงพูดในไฟล์เสียงที่อัปโหลด")
                if not fallback_title:
                    fallback_title = f"สรุปเสียง: {Path(uploaded_filename).stem}"
            else:
                extracted_text = transcript_input or text_input
                if not extracted_text:
                    raise ValueError("กรุณาอัปโหลดไฟล์เสียงหรือบันทึกเสียงพูดก่อนสรุป")
                if not fallback_title:
                    fallback_title = "สรุปบันทึกเสียงการประชุม"

        # Step 3: Call AI LLM
        current_step = 3
        tpl_html: Optional[str] = None
        tpl_name: Optional[str] = None
        if template_id:
            with get_db() as db:
                tpl_row = _load_accessible_template(db, template_id, user["id"])
            if tpl_row:
                tpl_html = tpl_row.get("content_html") or None
                tpl_name = tpl_row.get("name") or None

        cfg = get_effective_ai_config()
        model_label = model_override or (f"groq/{cfg['groq_llm_model']}" if cfg.get("ai_provider") == "groq" and cfg.get("groq_api_key") else cfg["model"])

        web_sources: list[dict[str, str]] = []
        if web_enrich:
            _update_bg_job(
                job_id,
                status="running",
                step_index=3,
                progress_pct=52,
                step_detail="กำลังค้นคว้าข้อมูลอ้างอิงที่เชื่อถือได้จากอินเทอร์เน็ต...",
            )
            web_sources = await fetch_verified_web_enrichment(fallback_title, extracted_text)

        web_note = f" + อ้างอิงเว็บ {len(web_sources)} แหล่ง" if web_sources else ""
        preview_tr = extracted_text[:4000] if source_type == "audio" else ""
        _update_bg_job(
            job_id,
            status="running",
            step_index=3,
            progress_pct=62,
            step_detail=f"ส่งให้ AI LLM ({model_label}) วิเคราะห์เนื้อหา {len(extracted_text):,} ตัวอักษร{web_note}...",
            result={
                "transcript_preview": preview_tr,
                "transcript_length": len(extracted_text),
                "transcript_meta": transcript_meta,
            } if preview_tr else None,
        )

        stored_source = extracted_text[:120_000]
        input_preview = re.sub(r"\s+", " ", extracted_text).strip()[:300]
        date_th = now_thai_date_str()
        author_name = user.get("display_name") or user.get("username") or "ผู้จัดทำเอกสาร"
        use_poonphol = ppg_context_mode or is_poonphol_template(tpl_name, tpl_html) or (tone == "corporate_memo")
        is_dual_sign = bool(tpl_html and "corp-sign-dual" in tpl_html)

        system_prompt = build_summary_system_prompt(
            mode=mode,
            detail_level=detail_level,
            tone=tone,
            custom_prompt=custom_prompt,
            template_html=tpl_html,
            template_name=tpl_name,
            cfg=cfg,
            date_th=date_th,
            author=author_name,
            ppg_context_mode=ppg_context_mode,
            web_sources=web_sources,
        )

        def _llm_progress(msg: str, frac: float) -> None:
            _update_bg_job(
                job_id,
                status="running",
                step_index=3,
                progress_pct=int(62 + 25 * frac),
                step_detail=f"{msg}{web_note}",
            )

        ai_res = await smart_summarize_text(
            extracted_text[:400_000],
            system_prompt=system_prompt,
            model=model_override,
            progress_cb=_llm_progress,
        )
        current_step = 4
        _update_bg_job(
            job_id,
            status="running",
            step_index=4,
            progress_pct=88,
            step_detail=f"จัดรูปแบบเอกสาร A4 และหัวกระดาษองค์กร ({ai_res['model_used']})...",
        )

        summary_html = sanitize_thai_llm_output(markdown_to_clean_html(ai_res["content"]))
        summary_html = summary_html.replace("{{date_th}}", date_th).replace("{{date}}", date_th).replace("{{author}}", author_name)
        summary_html = append_web_reference_box(summary_html, web_sources)
        doc_title = title_input or extract_title_from_html(summary_html, fallback_title)
        if use_poonphol:
            summary_html = ensure_poonphol_structure(
                summary_html,
                title=doc_title,
                author=author_name,
                date_th=date_th,
                is_dual_sign=is_dual_sign,
                branding=get_branding_settings(),
            )
        summary_text = html_to_plain_text(summary_html)
        duration_sec = round(time.perf_counter() - t_start, 2)
        ai_latency_ms = ai_res["latency_ms"]
        model_used = ai_res["model_used"]

        # Step 5: Save to database
        current_step = 5
        now = now_str()
        with get_db() as db:
            if folder_id is not None:
                f_row = db.fetchone("SELECT id FROM folders WHERE id = ? AND user_id = ?", (folder_id, user["id"]))
                if not f_row:
                    folder_id = None

            doc_id = db.insert(
                """
                INSERT INTO documents
                    (user_id, folder_id, title, content_html, content_text, source_type, tags, page_orientation, is_shared, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'portrait', 0, ?, ?)
                """,
                (user["id"], folder_id, doc_title, summary_html, summary_text, source_type, mode, now, now),
            )
            if uploaded_file_record_id:
                db.execute("UPDATE uploaded_files SET document_id = ? WHERE id = ?", (doc_id, uploaded_file_record_id))
            db.insert(
                """
                INSERT INTO document_versions (document_id, version_number, title, content_html, created_at)
                VALUES (?, 1, ?, ?, ?)
                """,
                (doc_id, doc_title, summary_html, now),
            )
            job_rec_id = db.insert(
                """
                INSERT INTO summary_jobs
                    (user_id, document_id, source_type, input_preview, transcript_text, mode, prompt_used, model_name, status, duration_sec, error_msg, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, '', ?)
                """,
                (user["id"], doc_id, source_type, input_preview, stored_source, mode, system_prompt[:1500], model_used, duration_sec, now),
            )

        log_system_event(
            user["id"],
            f"summarize.bg.{source_type}",
            200,
            ai_latency_ms=ai_latency_ms,
            details=f"job={job_id} doc_id={doc_id} mode={mode} model={model_used}",
        )
        _update_bg_job(
            job_id,
            status="completed",
            step_index=5,
            progress_pct=100,
            step_label="สรุปและบันทึกเอกสาร A4 เรียบร้อยแล้ว",
            step_detail=f"โมเดล {model_used} · ใช้เวลา {duration_sec} วิ",
            document_id=doc_id,
            result={
                "document_id": doc_id,
                "title": doc_title,
                "model_used": model_used,
                "ai_latency_ms": ai_latency_ms,
                "duration_sec": duration_sec,
                "summary_job_id": job_rec_id,
                "transcript_meta": transcript_meta,
                "transcript_preview": stored_source[:4000] if source_type == "audio" else "",
                "transcript_length": len(stored_source),
            },
        )
    except asyncio.CancelledError:
        _update_bg_job(
            job_id,
            status="cancelled",
            step_index=current_step,
            progress_pct=min(95, current_step * 20),
            step_label="ยกเลิกงานแล้ว (Killed)",
            error_msg="ผู้ใช้สั่งหยุดกระบวนการ (Kill Process)",
        )
        raise
    except Exception as exc:
        if job_id in _CANCELLED_JOBS:
            return
        log_system_event(user["id"], f"summarize.bg.{source_type}.failed", 500, details=f"job={job_id} err={exc}")
        _update_bg_job(
            job_id,
            status="failed",
            step_index=current_step,
            progress_pct=min(95, current_step * 20),
            step_label="เกิดข้อผิดพลาดระหว่างประมวลผล",
            error_msg=str(exc),
        )


@app.post("/api/ai/test")
async def api_test_ai_llm(user: dict[str, Any] = Depends(get_current_user)):
    t0 = time.perf_counter()
    try:
        res = await call_ai_chat(
            [{"role": "user", "content": "ตอบสั้นๆ 1 ประโยคเป็นภาษาไทยว่า ระบบ AI LLM ของ Sarup AI พร้อมทำงานแล้ว"}],
            temperature=0.1,
            max_tokens=64,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        log_system_event(user["id"], "ai.test", 200, ai_latency_ms=elapsed_ms, details=f"model={res['model_used']}")
        return {
            "ok": True,
            "model_used": res["model_used"],
            "latency_ms": res["latency_ms"],
            "reply": res["content"],
        }
    except Exception as exc:
        log_system_event(user["id"], "ai.test.failed", 502, details=str(exc))
        raise HTTPException(status_code=502, detail=f"ทดสอบ AI LLM ไม่สำเร็จ: {exc}")


def _resolve_reused_upload(upload_id: int, user: dict[str, Any]) -> dict[str, Any]:
    with get_db() as db:
        row = db.fetchone("SELECT * FROM uploaded_files WHERE id = ?", (upload_id,))
    if not row:
        raise HTTPException(status_code=404, detail="ไม่พบไฟล์ที่เคยอัปโหลดไว้")
    if row["user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="ไม่มีสิทธิ์ใช้ไฟล์นี้")
    target = _safe_upload_path(row["stored_name"])
    if not target.is_file():
        raise HTTPException(status_code=404, detail="ไฟล์ต้นฉบับถูกลบออกจากเซิร์ฟเวอร์แล้ว")
    return {
        "id": row["id"],
        "original_name": row.get("original_name") or target.name,
        "file_type": row.get("file_type") or "document",
        "path": str(target),
    }


@app.post("/api/jobs/transcribe")
async def api_start_transcribe_job(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    content_type = (request.headers.get("content-type") or "").lower()
    language = "auto"
    saved_path = ""
    filename = "recording.mp3"

    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        language = str(form.get("language") or "auto").strip().lower()
        raw_uid = str(form.get("upload_id") or "").strip()
        upload = form.get("file")
        if raw_uid.isdigit():
            reused = _resolve_reused_upload(int(raw_uid), user)
            saved_path = reused["path"]
            filename = reused["original_name"]
        elif upload is not None and hasattr(upload, "read"):
            filename = getattr(upload, "filename", "") or "recording.mp3"
            saved = await _persist_upload_stream(upload, user["id"], file_type="audio", max_bytes=MAX_UPLOAD_BYTES)
            saved_path = saved["path"]
        else:
            raise HTTPException(status_code=400, detail="กรุณาอัปโหลดไฟล์เสียงหรือเลือกไฟล์ที่เคยอัปโหลดไว้")
    else:
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="รูปแบบคำขอไม่ถูกต้อง")
        language = str(body.get("language") or "auto").strip().lower()
        raw_uid = body.get("upload_id")
        if not raw_uid or not str(raw_uid).isdigit():
            raise HTTPException(status_code=400, detail="กรุณาระบุ upload_id ของไฟล์เสียง")
        reused = _resolve_reused_upload(int(raw_uid), user)
        saved_path = reused["path"]
        filename = reused["original_name"]

    job = _create_bg_job(
        user["id"],
        "transcribe",
        f"ถอดเสียง: {filename}",
        [
            "เตรียมไฟล์เสียงบนเซิร์ฟเวอร์",
            "แปลงไฟล์และถอดเสียงด้วย Whisper (Colab GPU)",
            "พร้อมตรวจสอบข้อความ",
        ],
    )
    _spawn_bg_task(job["id"], _run_bg_transcribe_job(job["id"], user["id"], saved_path, filename, language))
    return {"ok": True, "job": job}


@app.post("/api/jobs/summarize")
async def api_start_summarize_job(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    content_type = (request.headers.get("content-type") or "").lower()
    source_type = "text"
    mode = "executive"
    detail_level = "deep"
    tone = "human_natural"
    language = "auto"
    text_input = ""
    url_input = ""
    transcript_input = ""
    custom_prompt = ""
    title_input = ""
    folder_id: Optional[int] = None
    template_id: Optional[int] = None
    model_override: Optional[str] = None
    uploaded_filename = ""
    uploaded_path = ""
    uploaded_file_record_id: Optional[int] = None
    ppg_context_mode = False
    default_web_enrich = str(get_all_settings().get("web_enrich_default", "0")).lower() in ("1", "true", "yes", "on")
    web_enrich = default_web_enrich

    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        source_type = str(form.get("source_type") or "text").strip().lower()
        mode = str(form.get("mode") or "executive").strip().lower()
        detail_level = str(form.get("detail_level") or "deep").strip().lower()
        tone = str(form.get("tone") or "human_natural").strip().lower()
        language = str(form.get("language") or "auto").strip().lower()
        text_input = str(form.get("text") or "").strip()
        url_input = str(form.get("url") or "").strip()
        transcript_input = str(form.get("transcript") or "").strip()
        custom_prompt = str(form.get("custom_prompt") or "").strip()
        title_input = str(form.get("title") or "").strip()
        model_override = str(form.get("model") or "").strip() or None
        raw_we = form.get("web_enrich")
        if raw_we is not None and str(raw_we).strip() != "":
            web_enrich = str(raw_we).strip().lower() in ("1", "true", "yes", "on")
        raw_fid = str(form.get("folder_id") or "").strip()
        if raw_fid.isdigit():
            folder_id = int(raw_fid)
        raw_tid = str(form.get("template_id") or "").strip()
        if raw_tid == "ppg_context":
            ppg_context_mode = True
            template_id = None
        elif raw_tid.isdigit():
            template_id = int(raw_tid)
        raw_uid = str(form.get("upload_id") or "").strip()
        upload = form.get("file")
        if upload is not None and hasattr(upload, "read"):
            uploaded_filename = getattr(upload, "filename", "") or ""
            ftype = "audio" if source_type == "audio" else "document"
            saved_rec = await _persist_upload_stream(upload, user["id"], file_type=ftype, max_bytes=MAX_UPLOAD_BYTES)
            uploaded_file_record_id = saved_rec["id"]
            uploaded_path = saved_rec["path"]
        elif raw_uid.isdigit():
            reused = _resolve_reused_upload(int(raw_uid), user)
            uploaded_file_record_id = reused["id"]
            uploaded_filename = reused["original_name"]
            uploaded_path = reused["path"]
            if reused["file_type"] == "audio":
                source_type = "audio"
            elif source_type not in ("file", "audio"):
                source_type = "file"
    else:
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="รูปแบบคำขอไม่ถูกต้อง")
        source_type = str(body.get("source_type") or "text").strip().lower()
        mode = str(body.get("mode") or "executive").strip().lower()
        detail_level = str(body.get("detail_level") or "deep").strip().lower()
        tone = str(body.get("tone") or "human_natural").strip().lower()
        language = str(body.get("language") or "auto").strip().lower()
        text_input = str(body.get("text") or "").strip()
        url_input = str(body.get("url") or "").strip()
        transcript_input = str(body.get("transcript") or "").strip()
        custom_prompt = str(body.get("custom_prompt") or "").strip()
        title_input = str(body.get("title") or "").strip()
        model_override = str(body.get("model") or "").strip() or None
        if body.get("folder_id") not in (None, "", 0, "0"):
            try:
                folder_id = int(body["folder_id"])
            except (TypeError, ValueError):
                folder_id = None
        if body.get("web_enrich") is not None:
            web_enrich = str(body.get("web_enrich")).strip().lower() in ("1", "true", "yes", "on")
        if str(body.get("template_id") or "").strip() == "ppg_context":
            ppg_context_mode = True
            template_id = None
        elif body.get("template_id") not in (None, "", 0, "0"):
            try:
                template_id = int(body["template_id"])
            except (TypeError, ValueError):
                template_id = None
        if body.get("upload_id") not in (None, "", 0, "0"):
            try:
                reused = _resolve_reused_upload(int(body["upload_id"]), user)
                uploaded_file_record_id = reused["id"]
                uploaded_filename = reused["original_name"]
                uploaded_path = reused["path"]
                if reused["file_type"] == "audio":
                    source_type = "audio"
                elif source_type not in ("file", "audio"):
                    source_type = "file"
            except HTTPException:
                raise
            except (TypeError, ValueError):
                pass

    if source_type not in ("text", "file", "url", "audio"):
        raise HTTPException(status_code=400, detail="source_type ไม่ถูกต้อง")

    step2_label = (
        "แปลงและถอดเสียงด้วย Whisper"
        if (source_type == "audio" and uploaded_path)
        else "ดึงข้อความจากเอกสาร / ต้นฉบับ"
    )
    job_title = title_input or (f"สรุป: {uploaded_filename}" if uploaded_filename else f"สรุปเนื้อหา ({source_type})")
    job = _create_bg_job(
        user["id"],
        "summarize",
        job_title,
        [
            "รับไฟล์และเตรียมข้อมูลต้นฉบับ",
            step2_label,
            "ส่งให้ AI LLM วิเคราะห์และสรุปเนื้อหา",
            "จัดรูปแบบหัวกระดาษและโครงสร้าง A4",
            "บันทึกเอกสารเรียบร้อย",
        ],
    )
    _spawn_bg_task(
        job["id"],
        _run_bg_summarize_job(
            job["id"],
            dict(user),
            {
                "source_type": source_type,
                "mode": mode if mode in ("executive", "bullets", "meeting", "custom") else "executive",
                "detail_level": detail_level if detail_level in ("concise", "standard", "deep") else "deep",
                "tone": tone if tone in ("human_natural", "corporate_memo", "executive", "team", "academic") else "human_natural",
                "language": language,
                "text_input": text_input,
                "url_input": url_input,
                "transcript_input": transcript_input,
                "custom_prompt": custom_prompt,
                "title_input": title_input,
                "folder_id": folder_id,
                "template_id": template_id,
                "model_override": model_override,
                "uploaded_filename": uploaded_filename,
                "uploaded_path": uploaded_path,
                "uploaded_file_record_id": uploaded_file_record_id,
                "ppg_context_mode": ppg_context_mode,
                "web_enrich": web_enrich,
            },
        )
    )
    return {"ok": True, "job": job}


@app.get("/api/jobs")
def api_list_bg_jobs(user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as db:
        rows = db.fetchall(
            "SELECT * FROM background_jobs WHERE user_id = ? ORDER BY created_at DESC LIMIT 15",
            (user["id"],),
        )
    return {"ok": True, "jobs": [_serialize_bg_job(r) for r in rows]}


@app.get("/api/jobs/{job_id}")
def api_get_bg_job(job_id: str, user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as db:
        row = db.fetchone("SELECT * FROM background_jobs WHERE id = ?", (job_id,))
    if not row:
        raise HTTPException(status_code=404, detail="ไม่พบงานประมวลผลนี้")
    if row["user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="ไม่มีสิทธิ์ดูงานนี้")
    return {"ok": True, "job": _serialize_bg_job(row)}


@app.post("/api/jobs/{job_id}/cancel")
async def api_cancel_bg_job(job_id: str, user: dict[str, Any] = Depends(get_current_user)):
    with get_db() as db:
        row = db.fetchone("SELECT * FROM background_jobs WHERE id = ?", (job_id,))
    if not row:
        raise HTTPException(status_code=404, detail="ไม่พบงานประมวลผลนี้")
    if row["user_id"] != user["id"] and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="ไม่มีสิทธิ์หยุดงานนี้")

    _CANCELLED_JOBS.add(job_id)
    local_killed = kill_local_audio_job(job_id)
    remote_killed = await cancel_remote_whisper(job_id)

    task = _ACTIVE_JOB_TASKS.get(job_id)
    task_cancelled = False
    if task is not None and not task.done():
        task.cancel()
        task_cancelled = True

    _update_bg_job(
        job_id,
        status="cancelled",
        step_index=int(row.get("step_index") or 1),
        progress_pct=int(row.get("progress_pct") or 0),
        step_label="ยกเลิกงานแล้ว (Killed)",
        error_msg="ผู้ใช้สั่งหยุดกระบวนการ (Kill Process)",
    )
    log_system_event(
        user["id"],
        "jobs.kill",
        200,
        details=f"job={job_id} task={task_cancelled} local={local_killed} colab={remote_killed}",
    )
    with get_db() as db:
        updated = db.fetchone("SELECT * FROM background_jobs WHERE id = ?", (job_id,))
    return {
        "ok": True,
        "killed": True,
        "task_cancelled": task_cancelled,
        "local_killed": local_killed,
        "remote_killed": remote_killed,
        "job": _serialize_bg_job(updated) if updated else None,
    }


# ---------------------------------------------------------------------------
# Static Frontend Serving (SPA + Assets)
# ---------------------------------------------------------------------------
@app.get("/static/{file_path:path}")
def serve_static(file_path: str):
    if not STATIC_DIR.exists():
        raise HTTPException(status_code=404, detail="Static directory not found")
    target = (STATIC_DIR / file_path).resolve()
    try:
        target.relative_to(STATIC_DIR.resolve())
    except ValueError:
        raise HTTPException(status_code=403, detail="Forbidden")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(str(target), headers={"Cache-Control": "no-cache"})


@app.get("/favicon.ico")
def serve_favicon():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
        '<rect width="32" height="32" rx="8" fill="#18181B"/>'
        '<path d="M18 6H10a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V12z" '
        'fill="none" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M18 6v6h6M12 17h8M12 21h5" fill="none" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round"/>'
        "</svg>"
    )
    return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/")
def serve_index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.is_file():
        return JSONResponse(
            {"ok": True, "service": "Sarup AI Backend", "version": APP_VERSION},
            status_code=200,
        )
    return FileResponse(str(index_file), headers={"Cache-Control": "no-cache"})
