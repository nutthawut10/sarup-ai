import base64
import html as html_lib
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

import pymysql
from pymysql.cursors import DictCursor

from app.config import (
    DEFAULT_ADMIN_EMAIL,
    DEFAULT_ADMIN_PASS,
    DEFAULT_ADMIN_USER,
    MYSQL_DB,
    MYSQL_HOST,
    MYSQL_PASSWORD,
    MYSQL_PORT,
    MYSQL_USER,
    SQLITE_DB_PATH,
    STORAGE_ENGINE,
)
from app.security import hash_password

APP_TZ = timezone(timedelta(hours=7))

THAI_MONTHS = [
    "มกราคม",
    "กุมภาพันธ์",
    "มีนาคม",
    "เมษายน",
    "พฤษภาคม",
    "มิถุนายน",
    "กรกฎาคม",
    "สิงหาคม",
    "กันยายน",
    "ตุลาคม",
    "พฤศจิกายน",
    "ธันวาคม",
]


def now_dt() -> datetime:
    return datetime.now(APP_TZ)


def now_str() -> str:
    return now_dt().strftime("%Y-%m-%d %H:%M:%S")


def now_thai_date_str() -> str:
    dt = now_dt()
    return f"{dt.day} {THAI_MONTHS[dt.month - 1]} พ.ศ. {dt.year + 543}"


PRIMARY_CORPORATE_MEMO_NAME = "บันทึกข้อความองค์กร (Poonphol Group / กุ๊ก)"
SECONDARY_CORPORATE_REPORT_NAME = "รายงานสรุปการประชุมและผลการดำเนินงาน (Poonphol Group)"

DEFAULT_POONPHOL_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 260 44" width="218" height="37" aria-label="Poonphol Group | กุ๊ก COOK">'
    '<g transform="translate(2,4)">'
    '<polygon points="18,1 34,10 34,26 18,35 2,26 2,10" fill="none" stroke="#C9A227" stroke-width="2.4"/>'
    '<polygon points="18,7 28,13 28,23 18,29 8,23 8,13" fill="#C9A227" opacity="0.22"/>'
    '<path d="M18,7 L18,29 M8,13 L28,23 M28,13 L8,23" stroke="#0E6B47" stroke-width="1.6"/>'
    '</g>'
    '<text x="44" y="23" font-family="Prompt, sans-serif" font-size="16" font-weight="700" fill="#0E6B47">Poonphol</text>'
    '<text x="44" y="37" font-family="Prompt, sans-serif" font-size="11.5" font-weight="600" fill="#C9A227" letter-spacing="1.4">group</text>'
    '<line x1="136" y1="7" x2="136" y2="37" stroke="#D4D4D8" stroke-width="1.4"/>'
    '<ellipse cx="176" cy="22" rx="28" ry="15" fill="#C81D25"/>'
    '<text x="176" y="26" text-anchor="middle" font-family="Prompt, sans-serif" font-size="13.5" font-weight="700" fill="#FFFFFF">กุ๊ก</text>'
    '<text x="210" y="26" font-family="Prompt, sans-serif" font-size="11" font-weight="700" fill="#C81D25" letter-spacing="0.8">COOK</text>'
    '</svg>'
)

DEFAULT_BRANDING: dict[str, Any] = {
    "logo_data_url": "",
    "logo_height": 42,
    "hashtag": "#NET ZERO TO SUSTAINABILITY",
    "department": "แผนกพัฒนาดิจิทัลและขับเคลื่อนนวัตกรรมองค์กร",
    "accent_color": "#007A5E",
    "banner_color": "#D6EEF8",
}


def _safe_hex_color(val: Any, default: str) -> str:
    s = str(val or "").strip()
    if re.match(r"^#[0-9A-Fa-f]{6}$", s):
        return s.upper()
    return default


_DEFAULT_LOGO_DATA_URL_CACHE: Optional[str] = None


def get_default_logo_data_url() -> str:
    global _DEFAULT_LOGO_DATA_URL_CACHE
    if _DEFAULT_LOGO_DATA_URL_CACHE is not None:
        return _DEFAULT_LOGO_DATA_URL_CACHE
    try:
        logo_path = Path(__file__).resolve().parent / "static" / "poonphol-cook-logo.png"
        if logo_path.is_file():
            raw = logo_path.read_bytes()
            _DEFAULT_LOGO_DATA_URL_CACHE = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
            return _DEFAULT_LOGO_DATA_URL_CACHE
    except OSError:
        pass
    _DEFAULT_LOGO_DATA_URL_CACHE = ""
    return ""


def build_corporate_letterhead_html(branding: Optional[dict[str, Any]] = None) -> str:
    b = branding or DEFAULT_BRANDING
    logo_url = str(b.get("logo_data_url") or "").strip() or get_default_logo_data_url()
    try:
        logo_h = max(24, min(72, int(b.get("logo_height") or 42)))
    except (TypeError, ValueError):
        logo_h = 42
    accent = _safe_hex_color(b.get("accent_color"), "#007A5E")
    hashtag = html_lib.escape(str(b.get("hashtag") or "#NET ZERO TO SUSTAINABILITY").strip())

    if logo_url.startswith("data:image/"):
        safe_src = html_lib.escape(logo_url, quote=True)
        logo_inner = (
            f'<img src="{safe_src}" alt="Poonphol Group | กุ๊ก COOK" class="corp-logo-img" '
            f'style="height: {logo_h}px; width: auto; max-width: 280px; object-fit: contain;" />'
        )
    else:
        logo_inner = DEFAULT_POONPHOL_SVG

    return (
        f'<div class="corp-letterhead" contenteditable="false" data-branding="1" '
        f'style="border-bottom-color: {accent};">'
        f'<div class="corp-logo-wrap">{logo_inner}</div>'
        f'<div class="corp-hashtag" style="color: {accent};">{hashtag}</div>'
        f"</div>"
    )


def apply_branding_to_corporate_html(html_str: str, branding: Optional[dict[str, Any]] = None) -> str:
    if not html_str:
        return html_str
    b = branding or get_branding_settings()
    new_lh = build_corporate_letterhead_html(b)
    banner_color = _safe_hex_color(b.get("banner_color"), "#D6EEF8")
    dept = html_lib.escape(str(b.get("department") or DEFAULT_BRANDING["department"]).strip())

    out = html_str
    # Replace existing corp-letterhead block cleanly (handles nested divs)
    lh_match = re.search(r'<div[^>]*class="[^"]*corp-letterhead[^"]*"[^>]*>', out, re.IGNORECASE)
    if lh_match:
        start = lh_match.start()
        depth = 0
        end = -1
        for m in re.finditer(r"<div\b|</div>", out[start:], re.IGNORECASE):
            if m.group(0).lower().startswith("<div"):
                depth += 1
            else:
                depth -= 1
                if depth == 0:
                    end = start + m.end()
                    break
        if end != -1:
            out = out[:start] + new_lh + out[end:]

    # Update default department text if present
    default_dept = DEFAULT_BRANDING["department"]
    if dept and dept != default_dept and f'<div class="corp-doc-dept">{default_dept}</div>' in out:
        out = out.replace(
            f'<div class="corp-doc-dept">{default_dept}</div>',
            f'<div class="corp-doc-dept">{dept}</div>',
            1,
        )

    # Apply banner_color to corp-subject-banner
    if banner_color != "#D6EEF8":
        out = re.sub(
            r'<div class="corp-subject-banner"(?:\s+style="[^"]*")?>',
            f'<div class="corp-subject-banner" style="background-color: {banner_color};">',
            out,
            count=1,
        )
    return out


POONPHOL_LETTERHEAD_HTML = build_corporate_letterhead_html(DEFAULT_BRANDING)


def is_mysql() -> bool:
    return STORAGE_ENGINE == "mysql"


def translate_qmarks_to_mysql(sql: str, has_params: bool = False) -> str:
    """Convert SQLite `?` placeholders outside quotes/comments to PyMySQL `%s`."""
    out: list[str] = []
    i = 0
    n = len(sql)
    in_single = False
    in_double = False
    in_backtick = False
    in_line_comment = False
    in_block_comment = False

    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""

        if in_line_comment:
            out.append("%%" if (has_params and ch == "%") else ch)
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                out.append("*/")
                in_block_comment = False
                i += 2
            else:
                out.append("%%" if (has_params and ch == "%") else ch)
                i += 1
            continue

        if in_single:
            if ch == "\\" and nxt:
                out.append(ch)
                out.append("%%" if (has_params and nxt == "%") else nxt)
                i += 2
            elif ch == "'" and nxt == "'":
                out.append("''")
                i += 2
            else:
                if ch == "'":
                    in_single = False
                out.append("%%" if (has_params and ch == "%") else ch)
                i += 1
            continue

        if in_double:
            if ch == "\\" and nxt:
                out.append(ch)
                out.append("%%" if (has_params and nxt == "%") else nxt)
                i += 2
            elif ch == '"' and nxt == '"':
                out.append('""')
                i += 2
            else:
                if ch == '"':
                    in_double = False
                out.append("%%" if (has_params and ch == "%") else ch)
                i += 1
            continue

        if in_backtick:
            if ch == "`" and nxt == "`":
                out.append("``")
                i += 2
            else:
                if ch == "`":
                    in_backtick = False
                out.append("%%" if (has_params and ch == "%") else ch)
                i += 1
            continue

        if ch == "'":
            in_single = True
            out.append(ch)
            i += 1
        elif ch == '"':
            in_double = True
            out.append(ch)
            i += 1
        elif ch == "`":
            in_backtick = True
            out.append(ch)
            i += 1
        elif ch == "-" and nxt == "-" and (i + 2 >= n or sql[i + 2] in (" ", "\t", "\r", "\n")):
            in_line_comment = True
            out.append("--")
            i += 2
        elif ch == "/" and nxt == "*":
            in_block_comment = True
            out.append("/*")
            i += 2
        elif ch == "?":
            out.append("%s")
            i += 1
        elif ch == "%" and has_params:
            out.append("%%")
            i += 1
        else:
            out.append(ch)
            i += 1

    return "".join(out)


class DBConnection:
    def __init__(self, conn: Any, mysql_mode: bool):
        self.conn = conn
        self.mysql_mode = mysql_mode

    def _exec(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        if self.mysql_mode:
            translated = translate_qmarks_to_mysql(sql, has_params=bool(params))
            cur = self.conn.cursor()
            if params:
                cur.execute(translated, params)
            else:
                cur.execute(translated)
            return cur
        else:
            cur = self.conn.cursor()
            if params:
                cur.execute(sql, params)
            else:
                cur.execute(sql)
            return cur

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        cur = self._exec(sql, params)
        rowcount = cur.rowcount
        cur.close()
        return rowcount

    def insert(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        cur = self._exec(sql, params)
        last_id = cur.lastrowid
        cur.close()
        return int(last_id or 0)

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> Optional[dict[str, Any]]:
        cur = self._exec(sql, params)
        row = cur.fetchone()
        cur.close()
        if row is None:
            return None
        return dict(row)

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        cur = self._exec(sql, params)
        rows = cur.fetchall()
        cur.close()
        return [dict(r) for r in rows]

    def commit(self) -> None:
        self.conn.commit()

    def rollback(self) -> None:
        self.conn.rollback()

    def close(self) -> None:
        self.conn.close()


def _open_connection() -> DBConnection:
    if is_mysql():
        conn = pymysql.connect(
            host=MYSQL_HOST,
            port=MYSQL_PORT,
            user=MYSQL_USER,
            password=MYSQL_PASSWORD,
            database=MYSQL_DB,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=False,
            connect_timeout=10,
            read_timeout=30,
            write_timeout=30,
        )
        return DBConnection(conn, mysql_mode=True)
    else:
        db_path = Path(SQLITE_DB_PATH)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return DBConnection(conn, mysql_mode=False)


@contextmanager
def get_db() -> Iterator[DBConnection]:
    db = _open_connection()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_db_health() -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        with get_db() as db:
            db.fetchone("SELECT 1 AS ok")
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "ok": True,
            "status": "ok",
            "engine": "mysql" if is_mysql() else "sqlite",
            "database": MYSQL_DB if is_mysql() else SQLITE_DB_PATH,
            "host": MYSQL_HOST if is_mysql() else "local",
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "ok": False,
            "status": "error",
            "engine": "mysql" if is_mysql() else "sqlite",
            "database": MYSQL_DB if is_mysql() else SQLITE_DB_PATH,
            "host": MYSQL_HOST if is_mysql() else "local",
            "latency_ms": latency_ms,
            "error": str(exc),
        }


SEED_TEMPLATES: list[dict[str, str]] = [
    {
        "name": PRIMARY_CORPORATE_MEMO_NAME,
        "category": "Corporate Memo",
        "description": "เทมเพลตหลักอย่างเป็นทางการของกลุ่มบริษัทพูลผล (Poonphol Group / กุ๊ก) พร้อมหัวกระดาษ #NET ZERO TO SUSTAINABILITY แถบเรื่องสีฟ้า และส่วนลงนาม",
        "content_html": (
            POONPHOL_LETTERHEAD_HTML
            + '<div class="corp-doc-title">บันทึก</div>'
            + '<div class="corp-doc-dept">แผนกพัฒนาดิจิทัลและขับเคลื่อนนวัตกรรมองค์กร</div>'
            + '<div class="corp-date">วันที่ {{date_th}}</div>'
            + '<table class="corp-meta-table"><tbody>'
            + '<tr><td>เรียน</td><td>กรรมการผู้จัดการ / ผู้บริหารที่เกี่ยวข้อง</td></tr>'
            + '<tr><td>ผ่าน</td><td>ผู้อำนวยการฝ่าย / ผู้จัดการแผนก</td></tr>'
            + '<tr><td>สำเนาเวียน</td><td>หน่วยงานที่เกี่ยวข้องเพื่อทราบ</td></tr>'
            + '</tbody></table>'
            + '<div class="corp-subject-banner">เรื่อง {{title}}</div>'
            + '<p class="corp-indent">สืบเนื่องจากการประชุมและตามที่บริษัทฯ ได้ดำเนินการพิจารณาเรื่องดังกล่าว '
            + 'ฝ่ายงานขอนำเสนอรายละเอียดและสาระสำคัญเพื่อประกอบการพิจารณาอนุมัติ ดังต่อไปนี้</p>'
            + '<h2>1. วัตถุประสงค์</h2>'
            + '<p class="corp-indent">ระบุวัตถุประสงค์หลักของการดำเนินงานหรือข้อเสนอในบันทึกฉบับนี้</p>'
            + '<h2>2. เหตุผลและความจำเป็น / สาระสำคัญ</h2>'
            + '<ul>'
            + '<li><strong>ประเด็นสำคัญ:</strong> สรุปข้อเท็จจริง ตัวเลข และบริบทที่เกี่ยวข้องอย่างชัดเจน</li>'
            + '<li><strong>ข้อจำกัด:</strong> ระบุปัญหา อุปสรรค หรือเงื่อนไขที่ต้องคำนึงถึง</li>'
            + '</ul>'
            + '<h2>3. รายละเอียดการดำเนินงาน / ผลการพิจารณา</h2>'
            + '<table class="corp-table">'
            + '<thead><tr><th>ลำดับ</th><th>รายการดำเนินงาน / ประเด็นพิจารณา</th><th>รายละเอียดและผลลัพธ์</th><th>ผู้รับผิดชอบ / กำหนดเวลา</th></tr></thead>'
            + '<tbody>'
            + '<tr><td>1</td><td>รายการที่ 1</td><td>ระบุรายละเอียดและตัวชี้วัดสำคัญ</td><td>หน่วยงานที่เกี่ยวข้อง</td></tr>'
            + '<tr><td>2</td><td>รายการที่ 2</td><td>ระบุรายละเอียดและตัวชี้วัดสำคัญ</td><td>หน่วยงานที่เกี่ยวข้อง</td></tr>'
            + '</tbody></table>'
            + '<h2>4. ข้อเสนอแนะและแนวทางการดำเนินการขั้นต่อไป</h2>'
            + '<p class="corp-indent">ระบุแนวทางดำเนินการ แผนงาน และผลที่คาดว่าจะได้รับ ทั้งนี้ ให้มีผลตั้งแต่วันที่กำหนดเป็นต้นไป</p>'
            + '<h2>5. เอกสารแนบ</h2>'
            + '<ul><li>เอกสารประกอบการพิจารณา (ถ้ามี)</li></ul>'
            + '<div class="corp-sign-block">'
            + '<p>จึงเรียนมาเพื่อพิจารณา</p>'
            + '<p style="margin-top:26px;">......................................................</p>'
            + '<p>({{author}})</p>'
            + '<p>ตำแหน่ง / แผนก</p>'
            + '</div>'
        ),
    },
    {
        "name": SECONDARY_CORPORATE_REPORT_NAME,
        "category": "Meeting & Report",
        "description": "รายงานสรุปการประชุมและตารางเปรียบเทียบผลการดำเนินงานมาตรฐาน Poonphol Group พร้อมตารางหมวดหมู่และส่วนลงนามคู่",
        "content_html": (
            POONPHOL_LETTERHEAD_HTML
            + '<div class="corp-doc-title">รายงานสรุปการประชุมและผลการดำเนินงาน</div>'
            + '<div class="corp-doc-dept">กลุ่มบริษัทพูลผล (Poonphol Group)</div>'
            + '<div class="corp-date">วันที่ {{date_th}}</div>'
            + '<table class="corp-meta-table"><tbody>'
            + '<tr><td>เรียน</td><td>คณะผู้บริหารและผู้เข้าร่วมประชุม</td></tr>'
            + '<tr><td>ผ่าน</td><td>ผู้อำนวยการฝ่าย</td></tr>'
            + '<tr><td>สำเนา</td><td>ทีมงานที่เกี่ยวข้อง</td></tr>'
            + '</tbody></table>'
            + '<div class="corp-subject-banner">เรื่อง {{title}}</div>'
            + '<p class="corp-indent">ตามที่บริษัทฯ ได้จัดการประชุมเพื่อติดตามความคืบหน้าและประเมินผลการดำเนินงาน '
            + 'ขอสรุปสาระสำคัญ ตารางเปรียบเทียบ และมติที่ประชุม ดังรายละเอียดต่อไปนี้</p>'
            + '<h2>1. ตารางสรุปเปรียบเทียบและผลการดำเนินงาน</h2>'
            + '<table class="corp-table">'
            + '<thead><tr><th>หมวดหมู่ / หัวข้อ</th><th>สถานะปัจจุบัน</th><th>ผลการพิจารณา / ข้อดี-ข้อเสีย</th><th>แนวทางดำเนินการ</th></tr></thead>'
            + '<tbody>'
            + '<tr class="corp-cat-blue"><td colspan="4"><strong>หมวดที่ 1: ด้านระบบงานและเทคโนโลยี</strong></td></tr>'
            + '<tr><td>หัวข้อย่อย 1.1</td><td>ระบุสถานะ</td><td><strong>ข้อดี:</strong> ... / <strong>ข้อจำกัด:</strong> ...</td><td>ระบุแผนดำเนินการ</td></tr>'
            + '<tr class="corp-cat-peach"><td colspan="4"><strong>หมวดที่ 2: ด้านการปฏิบัติงานและกระบวนการ</strong></td></tr>'
            + '<tr><td>หัวข้อย่อย 2.1</td><td>ระบุสถานะ</td><td>รายละเอียดผลกระทบและข้อเสนอ</td><td>ระบุแผนดำเนินการ</td></tr>'
            + '<tr class="corp-cat-green"><td colspan="4"><strong>หมวดที่ 3: ด้านความยั่งยืนและงบประมาณ</strong></td></tr>'
            + '<tr><td>หัวข้อย่อย 3.1</td><td>ระบุสถานะ</td><td>ความคุ้มค่าและผลลัพธ์ที่คาดหวัง</td><td>ระบุแผนดำเนินการ</td></tr>'
            + '</tbody></table>'
            + '<h2>2. สรุปมติที่ประชุมและรายการติดตามงาน (Action Items)</h2>'
            + '<table class="corp-table">'
            + '<thead><tr><th>รายการงาน</th><th>ผู้รับผิดชอบ</th><th>กำหนดแล้วเสร็จ</th><th>สถานะ</th></tr></thead>'
            + '<tbody>'
            + '<tr><td>ระบุงานที่ต้องดำเนินการ</td><td>ระบุผู้รับผิดชอบ</td><td>{{date_th}}</td><td>✓ มอบหมายแล้ว</td></tr>'
            + '</tbody></table>'
            + '<div class="corp-sign-dual">'
            + '<div>'
            + '<p>ผู้จัดทำรายงาน</p>'
            + '<p style="margin-top:26px;">......................................................</p>'
            + '<p>({{author}})</p>'
            + '<p>ตำแหน่ง / แผนก</p>'
            + '</div>'
            + '<div>'
            + '<p>ผู้ตรวจสอบ / ผู้อนุมัติ</p>'
            + '<p style="margin-top:26px;">......................................................</p>'
            + '<p>(......................................................)</p>'
            + '<p>ผู้อำนวยการฝ่าย / ผู้บริหาร</p>'
            + '</div>'
            + '</div>'
        ),
    },
    {
        "name": "รายงานการประชุม (Minutes of Meeting)",
        "category": "Meeting",
        "description": "เทมเพลตมาตรฐานสำหรับบันทึกรายงานการประชุม วาระ มติที่ประชุม และตาราง Action Items",
        "content_html": (
            "<h1>{{title}}</h1>"
            "<p><strong>วันที่ประชุม:</strong> {{date}} &nbsp;|&nbsp; <strong>ผู้บันทึก:</strong> {{author}}</p>"
            "<hr>"
            "<h2>1. ข้อมูลทั่วไป</h2>"
            "<ul>"
            "<li><strong>หัวข้อการประชุม:</strong> {{title}}</li>"
            "<li><strong>สถานที่ / ช่องทาง:</strong> ห้องประชุม / Online Meeting</li>"
            "<li><strong>ผู้เข้าร่วมประชุม:</strong> ระบุรายชื่อผู้เข้าร่วม</li>"
            "</ul>"
            "<h2>2. สรุปสาระสำคัญและมติที่ประชุม</h2>"
            "<p>สรุปประเด็นหลักที่ได้หารือและข้อสรุปร่วมกันของทีม</p>"
            "<h2>3. แผนการดำเนินงาน (Action Items)</h2>"
            "<table>"
            "<thead><tr><th>รายการงาน (Task)</th><th>ผู้รับผิดชอบ (Owner)</th><th>กำหนดส่ง (Due Date)</th></tr></thead>"
            "<tbody>"
            "<tr><td>ระบุรายละเอียดงานที่ 1</td><td>ชื่อผู้รับผิดชอบ</td><td>{{date}}</td></tr>"
            "<tr><td>ระบุรายละเอียดงานที่ 2</td><td>ชื่อผู้รับผิดชอบ</td><td>{{date}}</td></tr>"
            "</tbody>"
            "</table>"
            "<h2>4. การนัดหมายครั้งถัดไป</h2>"
            "<p>ระบุวัน เวลา และวาระสำหรับการติดตามผลครั้งต่อไป</p>"
        ),
    },
    {
        "name": "บันทึกข้อความภายใน (Internal Memo)",
        "category": "Memo",
        "description": "บันทึกข้อความทางการสำหรับสื่อสารภายในองค์กร แจ้งนโยบาย หรือขออนุมัติ",
        "content_html": (
            "<h1>บันทึกข้อความ</h1>"
            "<p><strong>เรื่อง:</strong> {{title}}</p>"
            "<p><strong>เรียน:</strong> ผู้บริหาร / หัวหน้าแผนก / ทีมงานที่เกี่ยวข้อง</p>"
            "<p><strong>จาก:</strong> {{author}} &nbsp;|&nbsp; <strong>วันที่:</strong> {{date}}</p>"
            "<hr>"
            "<h2>1. ความเป็นมาและวัตถุประสงค์</h2>"
            "<p>อธิบายเหตุผล ความสำคัญ และบริบทของเรื่องที่ต้องการนำเสนอ</p>"
            "<h2>2. รายละเอียดการดำเนินงาน</h2>"
            "<ul>"
            "<li>ประเด็นที่ 1: รายละเอียดและผลกระทบ</li>"
            "<li>ประเด็นที่ 2: แนวทางปฏิบัติและทรัพยากรที่ต้องใช้</li>"
            "</ul>"
            "<h2>3. ข้อเสนอเพื่อพิจารณา / อนุมัติ</h2>"
            "<p>จึงเรียนมาเพื่อโปรดพิจารณาอนุมัติ / รับทราบ และดำเนินการในส่วนที่เกี่ยวข้องต่อไป</p>"
        ),
    },
    {
        "name": "บทสรุปผู้บริหาร (Executive Brief)",
        "category": "Executive",
        "description": "สรุปประเด็นสำคัญ ภาพรวมเชิงกลยุทธ์ ตัวชี้วัด และข้อเสนอแนะสำหรับผู้บริหาร",
        "content_html": (
            "<h1>{{title}}</h1>"
            "<p><strong>Executive Brief</strong> &nbsp;|&nbsp; <strong>จัดทำโดย:</strong> {{author}} &nbsp;|&nbsp; <strong>วันที่:</strong> {{date}}</p>"
            "<hr>"
            "<h2>1. ภาพรวมผู้บริหาร (Executive Overview)</h2>"
            "<p>สรุปใจความสำคัญที่สุดใน 3-4 บรรทัด เพื่อให้ผู้บริหารเข้าใจภาพรวมได้ทันที</p>"
            "<h2>2. ประเด็นสำคัญ (Key Highlights)</h2>"
            "<ul>"
            "<li><strong>โอกาสหลัก:</strong> ระบุประเด็นที่สร้างมูลค่าสูงสุด</li>"
            "<li><strong>ความเสี่ยงที่ต้องเฝ้าระวัง:</strong> ระบุข้อจำกัดหรือความท้าทาย</li>"
            "<li><strong>ผลลัพธ์ที่คาดหวัง:</strong> ระบุ KPI หรือเป้าหมายเชิงตัวเลข</li>"
            "</ul>"
            "<h2>3. ข้อเสนอแนะเชิงกลยุทธ์ (Recommendations)</h2>"
            "<ol>"
            "<li>ระยะเร่งด่วน (Quick Win): ระบุสิ่งที่เริ่มทำได้ทันที</li>"
            "<li>ระยะกลาง-ยาว: ระบุแผนขยายผลและงบประมาณ</li>"
            "</ol>"
        ),
    },
    {
        "name": "รายงานความคืบหน้าโปรเจกต์ (Project Report)",
        "category": "Project",
        "description": "รายงานสถานะโครงการ ความสำเร็จในรอบสัปดาห์ อุปสรรค และแผนงานสัปดาห์ถัดไป",
        "content_html": (
            "<h1>{{title}}</h1>"
            "<p><strong>ผู้รายงาน:</strong> {{author}} &nbsp;|&nbsp; <strong>วันที่รายงาน:</strong> {{date}} &nbsp;|&nbsp; <strong>สถานะรวม:</strong> On Track</p>"
            "<hr>"
            "<h2>1. ผลงานที่เสร็จสมบูรณ์ในรอบนี้ (Completed)</h2>"
            "<ul>"
            "<li>งานที่แล้วเสร็จรายการที่ 1</li>"
            "<li>งานที่แล้วเสร็จรายการที่ 2</li>"
            "</ul>"
            "<h2>2. งานที่กำลังดำเนินการ (In Progress)</h2>"
            "<table>"
            "<thead><tr><th>งาน / Milestone</th><th>ความคืบหน้า (%)</th><th>กำหนดแล้วเสร็จ</th></tr></thead>"
            "<tbody>"
            "<tr><td>พัฒนาฟีเจอร์หลัก</td><td>75%</td><td>{{date}}</td></tr>"
            "<tr><td>ทดสอบระบบและปรับปรุงประสิทธิภาพ</td><td>40%</td><td>{{date}}</td></tr>"
            "</tbody>"
            "</table>"
            "<h2>3. ปัญหา อุปสรรค และความช่วยเหลือที่ต้องการ (Blockers)</h2>"
            "<p>ระบุประเด็นติดขัดและแนวทางแก้ไขที่เสนอ</p>"
            "<h2>4. แผนงานในรอบถัดไป (Next Steps)</h2>"
            "<ul>"
            "<li>เป้าหมายสำคัญสำหรับสัปดาห์หน้า</li>"
            "</ul>"
        ),
    },
]


def _mysql_ddl() -> list[str]:
    return [
        """
        CREATE TABLE IF NOT EXISTS users (
            id INT AUTO_INCREMENT PRIMARY KEY,
            username VARCHAR(191) NOT NULL UNIQUE,
            email VARCHAR(255) DEFAULT '',
            display_name VARCHAR(255) DEFAULT '',
            password_hash VARCHAR(255) NOT NULL,
            role VARCHAR(32) NOT NULL DEFAULT 'user',
            is_active TINYINT(1) NOT NULL DEFAULT 1,
            created_at VARCHAR(32) NOT NULL,
            updated_at VARCHAR(32) NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS folders (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            name VARCHAR(255) NOT NULL,
            parent_id INT NULL,
            created_at VARCHAR(32) NOT NULL,
            INDEX idx_folders_user (user_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS documents (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            folder_id INT NULL,
            title VARCHAR(500) NOT NULL,
            content_html LONGTEXT NOT NULL,
            content_text LONGTEXT NOT NULL,
            source_type VARCHAR(32) NOT NULL DEFAULT 'manual',
            tags VARCHAR(500) NOT NULL DEFAULT '',
            page_orientation VARCHAR(16) NOT NULL DEFAULT 'portrait',
            is_shared TINYINT(1) NOT NULL DEFAULT 0,
            share_token VARCHAR(191) NULL UNIQUE,
            share_expires_at VARCHAR(32) NULL,
            created_at VARCHAR(32) NOT NULL,
            updated_at VARCHAR(32) NOT NULL,
            INDEX idx_docs_user (user_id),
            INDEX idx_docs_folder (folder_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS document_versions (
            id INT AUTO_INCREMENT PRIMARY KEY,
            document_id INT NOT NULL,
            version_number INT NOT NULL,
            title VARCHAR(500) NOT NULL,
            content_html LONGTEXT NOT NULL,
            created_at VARCHAR(32) NOT NULL,
            INDEX idx_versions_doc (document_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS templates (
            id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(255) NOT NULL,
            category VARCHAR(64) NOT NULL DEFAULT 'General',
            description TEXT NOT NULL,
            content_html LONGTEXT NOT NULL,
            is_global TINYINT(1) NOT NULL DEFAULT 0,
            created_by INT NULL,
            created_at VARCHAR(32) NOT NULL,
            INDEX idx_templates_global (is_global)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS summary_jobs (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            document_id INT NULL,
            source_type VARCHAR(32) NOT NULL,
            input_preview TEXT NOT NULL,
            transcript_text LONGTEXT NOT NULL,
            mode VARCHAR(32) NOT NULL,
            prompt_used TEXT NOT NULL,
            model_name VARCHAR(128) NOT NULL DEFAULT '',
            status VARCHAR(32) NOT NULL DEFAULT 'completed',
            duration_sec DOUBLE NOT NULL DEFAULT 0,
            error_msg TEXT NOT NULL,
            created_at VARCHAR(32) NOT NULL,
            INDEX idx_jobs_user (user_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS system_logs (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NULL,
            action VARCHAR(128) NOT NULL,
            ai_latency_ms DOUBLE NULL,
            status_code INT NOT NULL DEFAULT 200,
            details TEXT NOT NULL,
            created_at VARCHAR(32) NOT NULL,
            INDEX idx_logs_created (created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS system_settings (
            setting_key VARCHAR(191) PRIMARY KEY,
            setting_value LONGTEXT NOT NULL,
            updated_at VARCHAR(32) NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS app_settings (
            setting_key VARCHAR(100) PRIMARY KEY,
            setting_value LONGTEXT NOT NULL,
            updated_at DATETIME NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS uploaded_files (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            original_name VARCHAR(500) NOT NULL,
            stored_name VARCHAR(255) NOT NULL,
            file_type VARCHAR(32) NOT NULL DEFAULT 'document',
            mime_type VARCHAR(128) DEFAULT '',
            size_bytes BIGINT NOT NULL DEFAULT 0,
            document_id INT NULL,
            created_at VARCHAR(32) NOT NULL,
            INDEX idx_uploads_user (user_id, created_at),
            CONSTRAINT fk_uploads_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS background_jobs (
            id VARCHAR(36) PRIMARY KEY,
            user_id INT NOT NULL,
            job_type VARCHAR(32) NOT NULL DEFAULT 'summarize',
            title VARCHAR(500) DEFAULT '',
            status VARCHAR(24) NOT NULL DEFAULT 'queued',
            step_index INT NOT NULL DEFAULT 0,
            total_steps INT NOT NULL DEFAULT 5,
            step_label VARCHAR(255) DEFAULT '',
            progress_pct INT NOT NULL DEFAULT 0,
            steps_json LONGTEXT,
            result_json LONGTEXT,
            error_msg TEXT,
            document_id INT NULL,
            created_at VARCHAR(32) NOT NULL,
            updated_at VARCHAR(32) NOT NULL,
            INDEX idx_bg_jobs_user (user_id, created_at),
            CONSTRAINT fk_bg_jobs_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ]


def _sqlite_ddl() -> list[str]:
    return [
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT DEFAULT '',
            display_name TEXT DEFAULT '',
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            parent_id INTEGER NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            folder_id INTEGER NULL,
            title TEXT NOT NULL,
            content_html TEXT NOT NULL,
            content_text TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'manual',
            tags TEXT NOT NULL DEFAULT '',
            page_orientation TEXT NOT NULL DEFAULT 'portrait',
            is_shared INTEGER NOT NULL DEFAULT 0,
            share_token TEXT NULL UNIQUE,
            share_expires_at TEXT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS document_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL,
            version_number INTEGER NOT NULL,
            title TEXT NOT NULL,
            content_html TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS templates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'General',
            description TEXT NOT NULL,
            content_html TEXT NOT NULL,
            is_global INTEGER NOT NULL DEFAULT 0,
            created_by INTEGER NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS summary_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            document_id INTEGER NULL,
            source_type TEXT NOT NULL,
            input_preview TEXT NOT NULL,
            transcript_text TEXT NOT NULL,
            mode TEXT NOT NULL,
            prompt_used TEXT NOT NULL,
            model_name TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'completed',
            duration_sec REAL NOT NULL DEFAULT 0,
            error_msg TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS system_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NULL,
            action TEXT NOT NULL,
            ai_latency_ms REAL NULL,
            status_code INTEGER NOT NULL DEFAULT 200,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS system_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS app_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS uploaded_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            original_name TEXT NOT NULL,
            stored_name TEXT NOT NULL,
            file_type TEXT NOT NULL DEFAULT 'document',
            mime_type TEXT DEFAULT '',
            size_bytes INTEGER NOT NULL DEFAULT 0,
            document_id INTEGER NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS background_jobs (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            job_type TEXT NOT NULL DEFAULT 'summarize',
            title TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'queued',
            step_index INTEGER NOT NULL DEFAULT 0,
            total_steps INTEGER NOT NULL DEFAULT 5,
            step_label TEXT DEFAULT '',
            progress_pct INTEGER NOT NULL DEFAULT 0,
            steps_json TEXT,
            result_json TEXT,
            error_msg TEXT,
            document_id INTEGER NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """,
    ]


def init_db() -> None:
    statements = _mysql_ddl() if is_mysql() else _sqlite_ddl()
    now = now_str()
    with get_db() as db:
        for stmt in statements:
            db.execute(stmt)

        # Seed default admin account
        admin = db.fetchone(
            "SELECT id FROM users WHERE username = ?",
            (DEFAULT_ADMIN_USER,),
        )
        if not admin:
            admin_id = db.insert(
                """
                INSERT INTO users (username, email, display_name, password_hash, role, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'admin', 1, ?, ?)
                """,
                (
                    DEFAULT_ADMIN_USER,
                    DEFAULT_ADMIN_EMAIL,
                    "Administrator",
                    hash_password(DEFAULT_ADMIN_PASS),
                    now,
                    now,
                ),
            )
        else:
            admin_id = int(admin["id"])

        # Seed 4 global Thai/English templates idempotently
        for tpl in SEED_TEMPLATES:
            existing = db.fetchone(
                "SELECT id FROM templates WHERE name = ? AND is_global = 1",
                (tpl["name"],),
            )
            if not existing:
                db.insert(
                    """
                    INSERT INTO templates (name, category, description, content_html, is_global, created_by, created_at)
                    VALUES (?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        tpl["name"],
                        tpl["category"],
                        tpl["description"],
                        tpl["content_html"],
                        admin_id,
                        now,
                    ),
                )


def get_setting(key: str, default: str = "") -> str:
    try:
        with get_db() as db:
            row = db.fetchone(
                "SELECT setting_value FROM system_settings WHERE setting_key = ?",
                (key,),
            )
            if row and row.get("setting_value") is not None:
                return str(row["setting_value"])
    except Exception:
        pass
    return default


def get_all_settings() -> dict[str, str]:
    with get_db() as db:
        rows = db.fetchall("SELECT setting_key, setting_value FROM system_settings")
    return {str(r["setting_key"]): str(r["setting_value"]) for r in rows}


def set_setting(key: str, value: str) -> None:
    now = now_str()
    with get_db() as db:
        existing = db.fetchone(
            "SELECT setting_key FROM system_settings WHERE setting_key = ?",
            (key,),
        )
        if existing:
            db.execute(
                "UPDATE system_settings SET setting_value = ?, updated_at = ? WHERE setting_key = ?",
                (value, now, key),
            )
        else:
            db.execute(
                "INSERT INTO system_settings (setting_key, setting_value, updated_at) VALUES (?, ?, ?)",
                (key, value, now),
            )


def get_app_setting(key: str, default: str = "") -> str:
    try:
        with get_db() as db:
            row = db.fetchone(
                "SELECT setting_value FROM app_settings WHERE setting_key = ?",
                (key,),
            )
            if row and row.get("setting_value") is not None:
                return str(row["setting_value"])
    except Exception:
        pass
    return default


def set_app_setting(key: str, value: str) -> None:
    now = now_str()
    with get_db() as db:
        existing = db.fetchone(
            "SELECT setting_key FROM app_settings WHERE setting_key = ?",
            (key,),
        )
        if existing:
            db.execute(
                "UPDATE app_settings SET setting_value = ?, updated_at = ? WHERE setting_key = ?",
                (value, now, key),
            )
        else:
            db.execute(
                "INSERT INTO app_settings (setting_key, setting_value, updated_at) VALUES (?, ?, ?)",
                (key, value, now),
            )


def get_branding_settings() -> dict[str, Any]:
    raw: dict[str, str] = {}
    try:
        with get_db() as db:
            rows = db.fetchall(
                "SELECT setting_key, setting_value FROM app_settings WHERE setting_key LIKE 'brand_%'"
            )
        raw = {str(r["setting_key"]): str(r["setting_value"]) for r in rows}
    except Exception:
        raw = {}

    logo_data_url = raw.get("brand_logo_data_url", "").strip()
    try:
        logo_height = max(24, min(72, int(raw.get("brand_logo_height", DEFAULT_BRANDING["logo_height"]))))
    except (TypeError, ValueError):
        logo_height = DEFAULT_BRANDING["logo_height"]

    hashtag = raw.get("brand_hashtag", DEFAULT_BRANDING["hashtag"]).strip() or DEFAULT_BRANDING["hashtag"]
    department = raw.get("brand_department", DEFAULT_BRANDING["department"]).strip() or DEFAULT_BRANDING["department"]
    accent_color = _safe_hex_color(raw.get("brand_accent_color"), DEFAULT_BRANDING["accent_color"])
    banner_color = _safe_hex_color(raw.get("brand_banner_color"), DEFAULT_BRANDING["banner_color"])

    return {
        "logo_data_url": logo_data_url,
        "has_custom_logo": bool(logo_data_url.startswith("data:image/")),
        "logo_height": logo_height,
        "hashtag": hashtag,
        "department": department,
        "accent_color": accent_color,
        "banner_color": banner_color,
    }


def update_branding_settings(updates: dict[str, Any]) -> dict[str, Any]:
    if "logo_data_url" in updates and updates["logo_data_url"] is not None:
        set_app_setting("brand_logo_data_url", str(updates["logo_data_url"]).strip())
    if "logo_height" in updates and updates["logo_height"] is not None:
        try:
            clamped = max(24, min(72, int(updates["logo_height"])))
        except (TypeError, ValueError):
            clamped = 42
        set_app_setting("brand_logo_height", str(clamped))
    if "hashtag" in updates and updates["hashtag"] is not None:
        val = str(updates["hashtag"]).strip()[:120]
        set_app_setting("brand_hashtag", val or DEFAULT_BRANDING["hashtag"])
    if "department" in updates and updates["department"] is not None:
        val = str(updates["department"]).strip()[:200]
        set_app_setting("brand_department", val or DEFAULT_BRANDING["department"])
    if "accent_color" in updates and updates["accent_color"] is not None:
        set_app_setting("brand_accent_color", _safe_hex_color(updates["accent_color"], DEFAULT_BRANDING["accent_color"]))
    if "banner_color" in updates and updates["banner_color"] is not None:
        set_app_setting("brand_banner_color", _safe_hex_color(updates["banner_color"], DEFAULT_BRANDING["banner_color"]))
    return get_branding_settings()


def log_system_event(
    user_id: Optional[int],
    action: str,
    status_code: int = 200,
    ai_latency_ms: Optional[float] = None,
    details: str = "",
) -> None:
    try:
        with get_db() as db:
            db.insert(
                """
                INSERT INTO system_logs (user_id, action, ai_latency_ms, status_code, details, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, action, ai_latency_ms, status_code, details[:2000], now_str()),
            )
    except Exception:
        pass
