import asyncio
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Optional

from app.config import DATA_DIR

SUPPORTED_AUDIO_EXTENSIONS = {
    ".mp3",
    ".wav",
    ".m4a",
    ".ogg",
    ".oga",
    ".opus",
    ".webm",
    ".aac",
    ".flac",
    ".mp4",
    ".3gp",
    ".wma",
    ".mkv",
    ".mov",
}

MAX_AUDIO_BYTES = 150 * 1024 * 1024  # 150 MB
WHISPER_MODEL_NAME = os.getenv("SARUP_WHISPER_MODEL", "tiny").strip() or "tiny"

_model_lock = threading.Lock()
_whisper_model: Any = None


def _get_whisper_model() -> Any:
    global _whisper_model
    if _whisper_model is not None:
        return _whisper_model
    with _model_lock:
        if _whisper_model is not None:
            return _whisper_model
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper ยังไม่ได้ติดตั้งบนเซิร์ฟเวอร์ (pip install faster-whisper)"
            ) from exc

        cache_dir = DATA_DIR / "whisper_cache"
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            download_root = str(cache_dir)
        except OSError:
            download_root = None

        _whisper_model = WhisperModel(
            WHISPER_MODEL_NAME,
            device="cpu",
            compute_type="int8",
            download_root=download_root,
        )
        return _whisper_model


def _format_mm_ss(seconds: float) -> str:
    total = max(0, int(seconds))
    mins, secs = divmod(total, 60)
    return f"[{mins:02d}:{secs:02d}]"


def _convert_to_wav_16k_mono(input_path: str, output_path: str) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        input_path,
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        output_path,
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=600,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ไม่พบโปรแกรม ffmpeg บนเซิร์ฟเวอร์สำหรับแปลงไฟล์เสียง") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("การแปลงไฟล์เสียงด้วย ffmpeg ใช้เวลานานเกินกำหนด") from exc

    if proc.returncode != 0 or not os.path.isfile(output_path):
        err_tail = proc.stderr.decode("utf-8", errors="replace")[-400:]
        raise RuntimeError(f"ไม่สามารถแปลงไฟล์เสียงได้ (ffmpeg error): {err_tail.strip()}")


def transcribe_audio_path(
    in_path: str,
    filename: str,
    language: Optional[str] = None,
) -> dict[str, Any]:
    if not in_path or not os.path.isfile(in_path):
        raise ValueError("ไม่พบไฟล์เสียงที่อัปโหลด")
    file_size = os.path.getsize(in_path)
    if file_size <= 0:
        raise ValueError("ไฟล์เสียงว่างเปล่า")
    if file_size > MAX_AUDIO_BYTES:
        raise ValueError("ขนาดไฟล์เสียงต้องไม่เกิน 150 MB")

    ext = Path(filename or in_path).suffix.lower()
    if ext not in SUPPORTED_AUDIO_EXTENSIONS:
        raise ValueError(
            "รองรับไฟล์เสียง/วิดีโอ: .mp3, .wav, .m4a, .ogg, .webm, .aac, .flac, .mp4, .3gp"
        )

    lang_param = (language or "").strip().lower()
    if not lang_param or lang_param == "auto":
        lang_arg: Optional[str] = None
    else:
        lang_arg = lang_param[:8]

    wav_path = ""
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as f_wav:
            wav_path = f_wav.name

        _convert_to_wav_16k_mono(in_path, wav_path)

        model = _get_whisper_model()
        segments_iter, info = model.transcribe(
            wav_path,
            language=lang_arg,
            beam_size=1,
            vad_filter=True,
        )

        segments: list[dict[str, Any]] = []
        lines: list[str] = []
        for seg in segments_iter:
            text = (seg.text or "").strip()
            if not text:
                continue
            ts = _format_mm_ss(seg.start)
            segments.append(
                {
                    "start": round(float(seg.start), 2),
                    "end": round(float(seg.end), 2),
                    "timestamp": ts,
                    "text": text,
                }
            )
            lines.append(f"{ts} {text}")

        transcript = "\n".join(lines).strip()
        duration_sec = round(float(getattr(info, "duration", 0.0) or 0.0), 2)
        detected_lang = str(getattr(info, "language", "") or lang_arg or "unknown")

        return {
            "transcript": transcript,
            "segments": segments,
            "language": detected_lang,
            "duration_sec": duration_sec,
        }
    finally:
        if wav_path and os.path.exists(wav_path):
            try:
                os.remove(wav_path)
            except OSError:
                pass


def transcribe_audio_file(
    filename: str,
    data: bytes,
    language: Optional[str] = None,
) -> dict[str, Any]:
    if not data:
        raise ValueError("ไฟล์เสียงว่างเปล่า")
    if len(data) > MAX_AUDIO_BYTES:
        raise ValueError("ขนาดไฟล์เสียงต้องไม่เกิน 150 MB")

    ext = Path(filename or "audio.mp3").suffix.lower()
    in_path = ""
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext or ".bin") as f_in:
            f_in.write(data)
            in_path = f_in.name
        return transcribe_audio_path(in_path, filename, language=language)
    finally:
        if in_path and os.path.exists(in_path):
            try:
                os.remove(in_path)
            except OSError:
                pass


async def transcribe_audio_path_async(
    in_path: str,
    filename: str,
    language: Optional[str] = None,
) -> dict[str, Any]:
    return await asyncio.to_thread(transcribe_audio_path, in_path, filename, language)


async def transcribe_audio_file_async(
    filename: str,
    data: bytes,
    language: Optional[str] = None,
) -> dict[str, Any]:
    return await asyncio.to_thread(transcribe_audio_file, filename, data, language)
