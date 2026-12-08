import asyncio
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

from app.ai_client import GROQ_API_BASE, get_effective_ai_config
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
_LOCAL_FFMPEG_PROCS: dict[str, subprocess.Popen[bytes]] = {}
_LOCAL_FFMPEG_LOCK = threading.Lock()


def kill_local_audio_job(job_id: str) -> bool:
    if not job_id:
        return False
    with _LOCAL_FFMPEG_LOCK:
        proc = _LOCAL_FFMPEG_PROCS.pop(job_id, None)
    if proc is not None and proc.poll() is None:
        try:
            proc.kill()
            return True
        except Exception:
            pass
    return False


async def cancel_remote_whisper(job_id: str) -> bool:
    if not job_id:
        return False
    cfg = get_effective_ai_config()
    base_url = cfg["base_url"].rstrip("/")
    api_key = cfg["api_key"]
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            resp = await client.post(f"{base_url}/audio/transcriptions/{job_id}/cancel", headers=headers)
            return resp.status_code == 200
    except Exception:
        return False


async def transcribe_via_ai_gateway(
    in_path: str,
    filename: str,
    language: Optional[str] = None,
    job_id: str = "",
    progress_cb: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    cfg = get_effective_ai_config()
    base_url = cfg["base_url"].rstrip("/")
    api_root = base_url[:-3] if base_url.endswith("/v1") else base_url
    api_key = cfg["api_key"]
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    lang_val = (language or "auto").strip().lower() or "auto"
    jid = job_id or "sarup"

    stop_poll = asyncio.Event()

    async def _poll_remote_progress() -> None:
        if not progress_cb:
            return
        while not stop_poll.is_set():
            try:
                await asyncio.wait_for(stop_poll.wait(), timeout=3.5)
                break
            except asyncio.TimeoutError:
                pass
            try:
                async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as pc:
                    r = await pc.get(f"{api_root}/api/whisper/jobs", params={"job_id": jid}, headers=headers)
                    if r.status_code == 200:
                        jobs = (r.json() or {}).get("jobs") or []
                        if jobs:
                            j = jobs[0]
                            pct = int(j.get("progress_pct") or 0)
                            phase = j.get("phase") or "กำลังถอดเสียงบน Colab GPU..."
                            dur = float(j.get("duration_sec") or 0)
                            proc_s = float(j.get("processed_sec") or 0)
                            segs = int(j.get("segments_count") or 0)
                            extra = ""
                            if dur > 0:
                                pm, ps = divmod(int(proc_s), 60)
                                dm, ds = divmod(int(dur), 60)
                                extra = f" ({pm:02d}:{ps:02d} / {dm:02d}:{ds:02d})"
                            if segs > 0:
                                extra += f" · {segs} ประโยค"
                            progress_cb(f"[{pct}%] {phase}{extra}")
            except Exception:
                pass

    poll_task = asyncio.create_task(_poll_remote_progress())
    try:
        with open(in_path, "rb") as f_in:
            files = {"file": (filename or Path(in_path).name, f_in, "application/octet-stream")}
            data = {"language": lang_val, "job_id": jid}
            async with httpx.AsyncClient(timeout=httpx.Timeout(1560.0, connect=15.0), follow_redirects=True) as client:
                resp = await client.post(
                    f"{base_url}/audio/transcriptions",
                    headers=headers,
                    files=files,
                    data=data,
                )
                if resp.status_code >= 400:
                    try:
                        err_body = resp.json()
                        msg = (err_body.get("error") or {}).get("message") or err_body.get("detail") or resp.text[:300]
                    except Exception:
                        msg = resp.text[:300]
                    raise RuntimeError(f"AI Gateway Whisper HTTP {resp.status_code}: {msg}")
                body = resp.json()
    finally:
        stop_poll.set()
        poll_task.cancel()

    if not isinstance(body, dict) or "transcript" not in body:
        raise RuntimeError("AI Gateway Whisper returned invalid payload")
    worker = body.get("worker_name") or "ai.nutthawut.dev"
    device = (body.get("device") or "gpu").upper()
    body["engine"] = f"{worker} ({device})"
    return body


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


# Vocabulary-style prompt (no full greeting sentences) — sentence prompts make Whisper echo them on silence
THAI_CORPORATE_PROMPT = (
    "บันทึกการประชุมภาษาไทย: วาระการประชุม, มติที่ประชุม, งบประมาณ, ล้านบาท, เปอร์เซ็นต์, "
    "โครงการ, พลังงาน, เชื้อเพลิง, ชีวมวล, หม้อไอน้ำ, กำลังการผลิต, ผู้รับผิดชอบ, กำหนดเสร็จ."
)

# Well-known Whisper hallucination phrases emitted on silence/music/noise (TH + EN)
_WHISPER_HALLUCINATION_PATTERNS = [
    r"ขอบคุณที่รับชม",
    r"ฝากกดติดตาม",
    r"กดติดตาม",
    r"กดไลค์",
    r"กดกระดิ่ง",
    r"ซับไตเติล",
    r"คำบรรยายโดย",
    r"แปลและเรียบเรียง",
    r"subtitles? by",
    r"thanks? for watching",
    r"please subscribe",
    r"amara\.org",
    r"^\s*บันทึกการประชุมภาษาไทย",
    r"วาระการประชุม, มติที่ประชุม",
    r"^\s*(ค่ะ|ครับ|อืม|เอ่อ|อ่า|ฮะ)[\s\.!]*$",
    r"^\s*[\.\u2026\-–—!?♪♫\s]+$",
]
_WHISPER_HALLUCINATION_RE = re.compile("|".join(_WHISPER_HALLUCINATION_PATTERNS), re.IGNORECASE)


def _build_whisper_prompt(filename: str = "") -> str:
    """Bias Whisper toward the meeting topic using the uploaded filename (often contains the subject)."""
    stem = Path(filename or "").stem
    stem = re.sub(r"[_\-\.]+", " ", stem)
    stem = re.sub(r"\b(audio|record(ing)?|voice|new|copy|final|v\d+|\d{6,})\b", " ", stem, flags=re.IGNORECASE)
    stem = re.sub(r"\s+", " ", stem).strip()
    if len(stem) >= 4 and re.search(r"[\u0E00-\u0E7Fa-zA-Z]{3,}", stem):
        return f"หัวข้อ: {stem[:80]}. {THAI_CORPORATE_PROMPT}"
    return THAI_CORPORATE_PROMPT


def _clean_segment_text(txt: str, prev_txt: str = "") -> str:
    s = re.sub(r"\s+", " ", (txt or "")).strip()
    if not s:
        return ""
    if _WHISPER_HALLUCINATION_RE.search(s) and len(s) < 60:
        return ""
    for _ in range(3):
        s2 = re.sub(r"(.{2,25}?)\1{2,}", r"\1", s)
        if s2 == s:
            break
        s = s2
    words = s.split(" ")
    dedup: list[str] = []
    for w in words:
        if not dedup or w != dedup[-1]:
            dedup.append(w)
    s = " ".join(dedup).strip()
    if not s:
        return ""
    compact = s.replace(" ", "")
    if len(compact) >= 18 and (len(set(compact)) / float(len(compact))) < 0.16:
        return ""
    if prev_txt and s == prev_txt:
        return ""
    return s


def _convert_to_wav_16k_mono(input_path: str, output_path: str, job_id: str = "") -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        input_path,
        "-vn",
        "-af",
        "highpass=f=80,lowpass=f=7600,loudnorm=I=-16:TP=-1.5:LRA=11",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        output_path,
    ]
    proc: Optional[subprocess.Popen[bytes]] = None
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if job_id:
            with _LOCAL_FFMPEG_LOCK:
                _LOCAL_FFMPEG_PROCS[job_id] = proc
        _, stderr_bytes = proc.communicate(timeout=600)
    except FileNotFoundError as exc:
        raise RuntimeError("ไม่พบโปรแกรม ffmpeg บนเซิร์ฟเวอร์สำหรับแปลงไฟล์เสียง") from exc
    except subprocess.TimeoutExpired as exc:
        if proc:
            proc.kill()
        raise RuntimeError("การแปลงไฟล์เสียงด้วย ffmpeg ใช้เวลานานเกินกำหนด") from exc
    finally:
        if job_id:
            with _LOCAL_FFMPEG_LOCK:
                _LOCAL_FFMPEG_PROCS.pop(job_id, None)

    if proc.returncode != 0 or not os.path.isfile(output_path):
        err_tail = (stderr_bytes or b"").decode("utf-8", errors="replace")[-400:]
        raise RuntimeError(f"ไม่สามารถแปลงไฟล์เสียงได้ (ffmpeg error): {err_tail.strip()}")


def transcribe_audio_path(
    in_path: str,
    filename: str,
    language: Optional[str] = None,
    job_id: str = "",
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

        _convert_to_wav_16k_mono(in_path, wav_path, job_id=job_id)

        model = _get_whisper_model()
        transcribe_kwargs: dict[str, Any] = {
            "language": lang_arg,
            "beam_size": 3,
            "condition_on_previous_text": False,
            "repetition_penalty": 1.2,
            "no_repeat_ngram_size": 3,
            "compression_ratio_threshold": 2.0,
            "no_speech_threshold": 0.6,
            "log_prob_threshold": -1.0,
            "vad_filter": True,
            "vad_parameters": {"min_silence_duration_ms": 600, "speech_pad_ms": 300},
        }
        # No initial_prompt: Whisper echoes prompt vocabulary verbatim into Thai transcripts
        segments_iter, info = model.transcribe(wav_path, **transcribe_kwargs)

        segments: list[dict[str, Any]] = []
        lines: list[str] = []
        prev_clean = ""
        for seg in segments_iter:
            text = _clean_segment_text(seg.text or "", prev_clean)
            if not text:
                continue
            prev_clean = text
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
            "engine": "Local Server (CPU)",
            "model": f"faster-whisper-{WHISPER_MODEL_NAME}",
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


def _probe_audio_duration(path: str) -> float:
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                path,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
        )
        if proc.returncode == 0:
            val = float((proc.stdout or b"").decode("utf-8", errors="ignore").strip() or 0.0)
            if val > 0:
                return val
    except Exception:
        pass
    return 0.0


def _speech_regions(audio_path: str) -> Optional[list[tuple[float, float]]]:
    """Silero VAD (bundled with faster-whisper) speech regions in seconds; None if VAD is unavailable."""
    try:
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except Exception:
        return None
    try:
        audio = decode_audio(audio_path, sampling_rate=16000)
        opts = VadOptions(min_silence_duration_ms=400, speech_pad_ms=250, min_speech_duration_ms=200)
        stamps = get_speech_timestamps(audio, vad_options=opts)
        return [(s["start"] / 16000.0, s["end"] / 16000.0) for s in stamps]
    except Exception:
        return None


def _overlap_with_regions(st: float, en: float, regions: list[tuple[float, float]]) -> float:
    total = 0.0
    for a, b in regions:
        if b <= st:
            continue
        if a >= en:
            break
        total += max(0.0, min(en, b) - max(st, a))
    return total


async def transcribe_via_groq_direct(
    in_path: str,
    filename: str,
    language: Optional[str] = None,
    job_id: str = "",
    groq_api_key: str = "",
    groq_whisper_model: str = "whisper-large-v3-turbo",
    progress_cb: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    if not groq_api_key:
        raise RuntimeError("ยังไม่ได้ตั้งค่า Groq API Key")
    safe_jid = re.sub(r"[^a-zA-Z0-9_-]", "", job_id or uuid.uuid4().hex[:10])[:40]
    chunk_dir = Path(tempfile.gettempdir()) / f"sarup_groq_{safe_jid}_{uuid.uuid4().hex[:6]}"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    studio_mp3 = chunk_dir / f"clean_{safe_jid}.flac"
    t0 = time.perf_counter()

    CHUNK_STEP_SEC = 420.0   # 7-minute core step
    CHUNK_OVERLAP_SEC = 4.0  # 4-second overlap prevents slicing words at boundaries

    try:
        if progress_cb:
            progress_cb("[8%] กำลังเตรียมเสียง (ปรับระดับเสียง + FLAC lossless 16kHz)...")

        def _encode_studio_mp3(audio_filter: str) -> subprocess.CompletedProcess[bytes]:
            cmd = [
                "ffmpeg",
                "-y",
                "-i",
                in_path,
                "-vn",
                "-af",
                audio_filter,
                "-ar",
                "16000",
                "-ac",
                "1",
                "-c:a",
                "flac",
                "-sample_fmt",
                "s16",
                str(studio_mp3),
            ]
            return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900, check=False)

        # A/B-tested on real Thai meeting audio: aggressive denoise (afftdn/dynaudnorm) DEGRADES Whisper accuracy
        # (avg_logprob -0.97 vs -0.30). Light high-pass + EBU R128 loudness normalization is the most accurate.
        studio_filter = "highpass=f=80,loudnorm=I=-16:TP=-1.5:LRA=11"
        proc = await asyncio.to_thread(_encode_studio_mp3, studio_filter)
        if proc.returncode != 0 or not studio_mp3.exists():
            fallback_filter = "anull"
            proc = await asyncio.to_thread(_encode_studio_mp3, fallback_filter)
        if proc.returncode != 0 or not studio_mp3.exists():
            err_tail = (proc.stderr or b"").decode("utf-8", errors="replace")[-300:]
            raise RuntimeError(f"ffmpeg studio preprocess failed: {err_tail.strip()}")

        audio_dur = await asyncio.to_thread(_probe_audio_duration, str(studio_mp3))
        chunk_specs: list[tuple[int, float, Path]] = []

        if audio_dur <= 0 or audio_dur <= (CHUNK_STEP_SEC + 15.0):
            chunk_specs.append((0, 0.0, studio_mp3))
        else:
            if progress_cb:
                progress_cb("[12%] กำลังแบ่งไฟล์เสียงแบบซ้อนเหลื่อม 4 วินาที (Overlap Chunking) ป้องกันคำขาดกลางประโยค...")

            def _slice_overlap_chunks() -> list[tuple[int, float, Path]]:
                specs: list[tuple[int, float, Path]] = []
                idx = 0
                start_s = 0.0
                while start_s < audio_dur:
                    cpath = chunk_dir / f"chunk_{safe_jid}_{idx:03d}.flac"
                    win_len = CHUNK_STEP_SEC + CHUNK_OVERLAP_SEC
                    cmd = [
                        "ffmpeg",
                        "-y",
                        "-ss",
                        f"{start_s:.2f}",
                        "-t",
                        f"{win_len:.2f}",
                        "-i",
                        str(studio_mp3),
                        "-c",
                        "copy",
                        str(cpath),
                    ]
                    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
                    if r.returncode == 0 and cpath.exists() and cpath.stat().st_size > 256:
                        specs.append((idx, start_s, cpath))
                    start_s += CHUNK_STEP_SEC
                    idx += 1
                return specs

            chunk_specs = await asyncio.to_thread(_slice_overlap_chunks)
            if not chunk_specs:
                chunk_specs.append((0, 0.0, studio_mp3))

        total_chunks = len(chunk_specs)
        sem = asyncio.Semaphore(3)
        completed = 0
        lang_val = (language or "").strip().lower()
        lang_arg = None if (not lang_val or lang_val == "auto") else lang_val[:8]
        headers = {"Authorization": f"Bearer {groq_api_key}"}

        # A/B-tested on real Thai meeting audio: whisper-large-v3 (avg_logprob -0.30) >> turbo (-1.28) for Thai.
        primary_wm = groq_whisper_model
        if lang_arg in ("th", None) and primary_wm == "whisper-large-v3-turbo":
            primary_wm = "whisper-large-v3"
        whisper_models = [primary_wm]
        alt_wm = "whisper-large-v3-turbo" if primary_wm == "whisper-large-v3" else "whisper-large-v3"
        whisper_models.append(alt_wm)

        async def _send_chunk(idx: int, offset_sec: float, cpath: Path) -> tuple[int, float, dict[str, Any]]:
            nonlocal completed
            # Voice Activity Detection: skip non-speech chunks entirely and remember speech regions
            regions = await asyncio.to_thread(_speech_regions, str(cpath))
            if regions is not None and sum(b - a for a, b in regions) < 0.6:
                completed += 1
                if progress_cb:
                    pct = min(96, max(15, int(15 + (completed / float(total_chunks)) * 80)))
                    progress_cb(f"[{pct}%] ช่วงที่ {completed}/{total_chunks} ไม่พบเสียงพูด (VAD) — ข้าม")
                return idx, offset_sec, {"segments": [], "text": "", "duration": 0.0, "_vad": []}
            async with sem:
                chunk_bytes = await asyncio.to_thread(cpath.read_bytes)
                last_err = ""
                body: Optional[dict[str, Any]] = None
                used_wm = primary_wm
                for attempt in range(4):
                    wm = whisper_models[0] if attempt < 2 else whisper_models[1]
                    used_wm = wm
                    form_data: dict[str, Any] = {
                        "model": wm,
                        "response_format": "verbose_json",
                        "temperature": "0",
                    }
                    if lang_arg:
                        form_data["language"] = lang_arg
                    # No text prompt: A/B tests showed Whisper echoes prompt vocabulary verbatim into Thai transcripts

                    files = {"file": (cpath.name, chunk_bytes, "audio/flac")}
                    async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=15.0)) as client:
                        resp = await client.post(
                            f"{GROQ_API_BASE}/audio/transcriptions",
                            headers=headers,
                            data=form_data,
                            files=files,
                        )
                    if resp.status_code == 200:
                        body = resp.json()
                        break
                    last_err = f"Groq Whisper HTTP {resp.status_code}: {resp.text[:250]}"
                    if resp.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                        await asyncio.sleep(2.5 * (attempt + 1))
                        continue
                    raise RuntimeError(last_err)
                if body is None:
                    raise RuntimeError(last_err or "Groq Whisper failed")

                # Whisper temperature fallback: low-confidence / looping chunk -> retry at T=0.2, keep the better pass
                def _chunk_quality(b: dict[str, Any]) -> float:
                    ss = b.get("segments") or []
                    if not ss:
                        return -9.0
                    tot = sum(max(0.01, float(s.get("end") or 0) - float(s.get("start") or 0)) for s in ss)
                    lp = sum(float(s.get("avg_logprob") or -2.0) * max(0.01, float(s.get("end") or 0) - float(s.get("start") or 0)) for s in ss) / tot
                    loops = sum(1 for s in ss if float(s.get("compression_ratio") or 1.0) > 2.4)
                    return lp - 0.35 * loops

                q0 = _chunk_quality(body)
                if q0 < -0.85:
                    try:
                        retry_form = dict(form_data)
                        retry_form["model"] = used_wm
                        retry_form["temperature"] = "0.2"
                        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=15.0)) as client:
                            r2 = await client.post(
                                f"{GROQ_API_BASE}/audio/transcriptions",
                                headers=headers,
                                data=retry_form,
                                files={"file": (cpath.name, chunk_bytes, "audio/flac")},
                            )
                        if r2.status_code == 200:
                            b2 = r2.json()
                            # Accept only if clearly more confident AND it does not drop content (coverage guard)
                            len0 = len(re.sub(r"\s+", "", str(body.get("text") or "")))
                            len2 = len(re.sub(r"\s+", "", str(b2.get("text") or "")))
                            end0 = max([float(s.get("end") or 0) for s in (body.get("segments") or [])] or [0.0])
                            end2 = max([float(s.get("end") or 0) for s in (b2.get("segments") or [])] or [0.0])
                            if _chunk_quality(b2) > q0 + 0.08 and len2 >= 0.9 * len0 and end2 >= end0 - 3.0:
                                body = b2
                    except Exception:
                        pass

                completed += 1
                if progress_cb:
                    pct = min(96, max(15, int(15 + (completed / float(total_chunks)) * 80)))
                    progress_cb(f"[{pct}%] Groq Whisper Studio Chunk {completed}/{total_chunks} ({used_wm})")
                if regions is not None:
                    body["_vad"] = regions
                return idx, offset_sec, body

        results = await asyncio.gather(*(_send_chunk(i, off, p) for i, off, p in chunk_specs))
        results.sort(key=lambda x: x[0])

        segments: list[dict[str, Any]] = []
        paragraphs: list[str] = []
        cur_para: list[str] = []
        cur_para_ts = ""
        last_end_sec = -10.0
        prev_clean = ""
        total_dur = audio_dur
        detected_lang = lang_arg or "th"

        def _flush_para() -> None:
            nonlocal cur_para, cur_para_ts
            if cur_para:
                paragraphs.append(f"{cur_para_ts} {' '.join(cur_para)}".strip())
                cur_para = []
                cur_para_ts = ""

        for idx, offset, body in results:
            c_dur = float(body.get("duration") or 0.0)
            total_dur = max(total_dur, offset + c_dur)
            if body.get("language"):
                detected_lang = str(body["language"])
            segs = body.get("segments") or []
            vad_regions = body.get("_vad")
            if body.get("_vad") == [] and not segs:
                continue
            if segs:
                for seg in segs:
                    # Drop segments that do not overlap detected speech (music, tones, noise hallucinations)
                    if vad_regions:
                        s0 = float(seg.get("start") or 0.0)
                        s1 = float(seg.get("end") or s0)
                        ov = _overlap_with_regions(s0, s1, vad_regions)
                        if ov < 0.5 and ov < 0.25 * max(0.1, s1 - s0):
                            continue
                    # Drop silent/low-confidence/looping hallucinations using Whisper telemetry
                    no_speech = float(seg.get("no_speech_prob") or 0.0)
                    avg_lp = float(seg.get("avg_logprob") or 0.0)
                    comp_ratio = float(seg.get("compression_ratio") or 1.0)
                    if no_speech > 0.72 or comp_ratio > 2.4 or (avg_lp < -1.10 and no_speech > 0.40):
                        continue
                    # Very short low-confidence fragments (tones, music, coughs) are classic Whisper hallucinations
                    seg_txt_raw = str(seg.get("text") or "").strip()
                    if len(seg_txt_raw.replace(" ", "")) < 14 and (avg_lp < -0.75 or no_speech > 0.35):
                        continue
                    st = round(offset + float(seg.get("start") or 0.0), 2)
                    en = round(offset + float(seg.get("end") or 0.0), 2)
                    # Deduplicate overlapping boundary region from previous chunk
                    if idx > 0 and st < (last_end_sec - 0.35):
                        continue
                    txt = _clean_segment_text(str(seg.get("text") or ""), prev_clean)
                    if not txt:
                        continue
                    prev_clean = txt
                    # Surface Whisper's own uncertainty so reviewers know which phrases to double-check
                    if avg_lp < -0.95 and not txt.endswith("(?)"):
                        txt = f"{txt} (?)"
                    ts = _format_mm_ss(st)
                    segments.append({"start": st, "end": en, "timestamp": ts, "text": txt})

                    # Natural paragraph grouping on speaker pauses >= 2.5s or every 4 utterances
                    if not cur_para:
                        cur_para_ts = ts
                    elif (st - last_end_sec) >= 2.5 or len(cur_para) >= 4:
                        _flush_para()
                        cur_para_ts = ts
                    cur_para.append(txt)
                    last_end_sec = max(last_end_sec, en)
            else:
                txt = _clean_segment_text(str(body.get("text") or ""), prev_clean)
                if txt:
                    prev_clean = txt
                    ts = _format_mm_ss(offset)
                    segments.append({"start": offset, "end": round(offset + c_dur, 2), "timestamp": ts, "text": txt})
                    _flush_para()
                    paragraphs.append(f"{ts} {txt}")

        _flush_para()
        return {
            "transcript": "\n\n".join(paragraphs).strip(),
            "segments": segments,
            "language": detected_lang,
            "duration_sec": round(total_dur, 2),
            "engine": "Groq Cloud LPU (Whisper Large-v3 + VAD + Overlap)",
            "model": primary_wm,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
    finally:
        for f in chunk_dir.glob("*"):
            try:
                f.unlink()
            except OSError:
                pass
        try:
            chunk_dir.rmdir()
        except OSError:
            pass


async def transcribe_audio_path_async(
    in_path: str,
    filename: str,
    language: Optional[str] = None,
    job_id: str = "",
    progress_cb: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    cfg = get_effective_ai_config()
    engine_pref = (cfg.get("whisper_engine") or "auto").strip().lower()
    groq_key = (cfg.get("groq_api_key") or "").strip()
    groq_w_model = (cfg.get("groq_whisper_model") or "whisper-large-v3-turbo").strip()

    if engine_pref == "local":
        if progress_cb:
            progress_cb("กำลังถอดเสียงด้วย Server CPU (Local Whisper)...")
        return await asyncio.to_thread(transcribe_audio_path, in_path, filename, language, job_id)

    # 1. Direct Groq Whisper when explicitly selected or auto with direct Groq key in sarup-ai
    if groq_key and engine_pref in ("groq", "auto"):
        try:
            if progress_cb:
                progress_cb("กำลังถอดเสียงความเร็วสูงด้วย Groq Cloud Whisper...")
            return await transcribe_via_groq_direct(
                in_path=in_path,
                filename=filename,
                language=language,
                job_id=job_id,
                groq_api_key=groq_key,
                groq_whisper_model=groq_w_model,
                progress_cb=progress_cb,
            )
        except asyncio.CancelledError:
            raise
        except Exception as groq_exc:
            if engine_pref == "groq":
                raise
            if progress_cb:
                progress_cb(f"Groq Direct ไม่พร้อม ({str(groq_exc)[:60]}) — สลับส่งไปยัง AI Gateway...")

    # 2. Try offloading to ai.nutthawut.dev (Groq / Colab T4 GPU)
    try:
        if progress_cb:
            progress_cb("กำลังส่งไฟล์เสียงไปแปลงและถอดความผ่าน AI Gateway (ai.nutthawut.dev)...")
        return await transcribe_via_ai_gateway(in_path, filename, language=language, job_id=job_id, progress_cb=progress_cb)
    except asyncio.CancelledError:
        raise
    except Exception as remote_exc:
        if engine_pref == "ai_gateway":
            raise
        if progress_cb:
            progress_cb(f"AI Gateway ไม่พร้อม ({str(remote_exc)[:80]}) — สลับถอดเสียงด้วย Server CPU อัตโนมัติ...")
        return await asyncio.to_thread(transcribe_audio_path, in_path, filename, language, job_id)


async def transcribe_audio_file_async(
    filename: str,
    data: bytes,
    language: Optional[str] = None,
) -> dict[str, Any]:
    if not data:
        raise ValueError("ไม่พบข้อมูลเสียงในไฟล์ที่อัปโหลด")
    ext = os.path.splitext((filename or "audio.webm").lower())[1]
    if not ext or len(ext) > 10:
        ext = ".webm"
    with tempfile.TemporaryDirectory(prefix="sarup_audio_mem_") as tmpdir:
        in_path = os.path.join(tmpdir, f"input{ext}")
        with open(in_path, "wb") as f:
            f.write(data)
        return await transcribe_audio_path_async(in_path, filename, language=language)
