import asyncio
import base64
import html as html_lib
import io
import json
import re
import time
from collections import deque
from html.parser import HTMLParser
from typing import Any, Callable, Optional
from urllib.parse import urlparse

import httpx
from docx import Document as DocxDocument
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX, WD_UNDERLINE
from urllib.parse import parse_qs, quote, unquote, urlparse
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.shared import Inches, Mm, Pt, RGBColor
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph as DocxParagraph
from pypdf import PdfReader

from app.config import AI_API_KEY, AI_BASE_URL, AI_MODEL
from app.database import (
    POONPHOL_LETTERHEAD_HTML,
    PRIMARY_CORPORATE_MEMO_NAME,
    SECONDARY_CORPORATE_REPORT_NAME,
    apply_branding_to_corporate_html,
    build_corporate_letterhead_html,
    get_all_settings,
    get_branding_settings,
    now_thai_date_str,
)

HUMAN_WRITING_RULES = (
    "กฎการเขียนภาษาไทยและภาษาอังกฤษแบบมืออาชีพ (ต้องปฏิบัติตามอย่างเคร่งครัด):\n"
    "1. เขียนให้เป็นธรรมชาติเหมือนมนุษย์ผู้เชี่ยวชาญเรียบเรียงเอง อ่านลื่นไหล แบ่งย่อหน้าเว้นบรรทัดสบายตา ไม่เขียนเป็นก้อนข้อความยาวติดกันเป็นพืด\n"
    "2. ห้ามใช้คำเปิดหรือคำสรุปแบบ AI สำเร็จรูป เช่น 'ในยุคปัจจุบัน', 'โดยสรุปแล้วสามารถกล่าวได้ว่า', "
    "'กล่าวโดยสรุป', 'จากข้อมูลข้างต้นสามารถสรุปได้ว่า', 'ทั้งนี้ทั้งนั้น', 'นับว่าเป็นสิ่งสำคัญอย่างยิ่ง'\n"
    "3. ห้ามใส่อีโมจิ (Emoji) พร่ำเพรื่อในเนื้อหาเอกสาร ใช้หัวข้อ เส้นคั่น (<hr>) ตัวหนา (<strong>) ขีดเส้นใต้ (<u>) และไฮไลต์ (<mark>) อย่างพอเหมาะแทน\n"
    "4. **กฎความแม่นยำ + บอกจุดที่ไม่มั่นใจ (Flag, Don't Guess):** รักษาข้อเท็จจริง ตัวเลข วันที่ จำนวนเงิน เปอร์เซ็นต์ ชื่อบุคคล ชื่อหน่วยงาน และมติที่ประชุมให้ตรงตามต้นฉบับทุกประการ ห้ามเดาหรือแต่งเติม "
    "**หากส่วนใดที่สำคัญแต่ไม่มั่นใจ (เช่น ชื่อคน/ตัวเลข/ศัพท์เทคนิคที่ฟังไม่ชัด หรือตีความได้หลายแบบ) ให้ใส่ได้แต่ต้องครอบด้วย "
    "<span class=\"unsure\" title=\"เหตุผลสั้นๆ\">...</span> เพื่อบอกผู้อ่านว่าควรตรวจสอบ** และสรุปรวมไว้ในกล่อง "
    "<div class=\"corp-review-box\"><strong>ประเด็นที่ควรตรวจสอบ (AI ไม่มั่นใจ)</strong><ul><li>...พร้อมเหตุผล</li></ul></div> ท้ายเอกสาร "
    "ส่วนที่เป็นเสียงรบกวน/คำที่ไม่มีความหมายเลยให้ตัดทิ้งได้ (ไม่ต้องฟลัก) และใช้การฟลักอย่างพอเหมาะ (เฉพาะที่สำคัญจริง)\n"
    "5. **เขียนให้เหมือนคนที่นั่งอยู่ในห้องประชุมจดเอง:** เล่าตามลำดับที่คุย ใครเสนออะไร ใครแย้ง/เห็นด้วย สุดท้ายตกลงอะไร "
    "ใช้สำนวนแบบเลขานุการจริง เช่น 'ที่ประชุมได้หารือกันถึง...', 'คุณ... ให้ความเห็นว่า...', 'อย่างไรก็ตาม มีข้อกังวลเรื่อง...', 'ท้ายที่สุดที่ประชุมเห็นชอบให้...' "
    "สลับความยาวประโยค เชื่อมเหตุผลด้วยคำเชื่อม (เนื่องจาก / จึง / ทั้งนี้ / ในขณะที่) ไม่เขียนเป็น bullet สั้นๆ ติดกันทั้งเอกสาร และหลีกเลี่ยงคำซ้ำซากแบบ AI"
)

DETAIL_LEVEL_GUIDES: dict[str, str] = {
    "concise": (
        "ระดับความละเอียด: กระชับ (Concise) — คัดเฉพาะใจความหลักและข้อสรุปที่ต้องรู้ทันที "
        "ตัดรายละเอียดปลีกย่อยออก แต่ยังคงตัวเลขและมติสำคัญครบถ้วน"
    ),
    "standard": (
        "ระดับความละเอียด: มาตรฐาน (Standard) — สรุปครบทุกหัวข้อหลักพร้อมบริบทและเหตุผลสนับสนุนอย่างสมดุล"
    ),
    "deep": (
        "ระดับความละเอียด: ละเอียดครบทุกประเด็น (Deep) — ครอบคลุมทุกประเด็นสำคัญ เหตุผลประกอบ "
        "รายละเอียดเชิงตัวเลข เงื่อนไข ข้อตกลง ข้อกังวล และขั้นตอนถัดไปอย่างครบถ้วนสมบูรณ์ ไม่ตกหล่นรายละเอียดสำคัญ"
    ),
}

TONE_GUIDES: dict[str, str] = {
    "human_natural": (
        "โทนภาษา: ธรรมชาติเหมือนคนเขียน (Human Natural) — สุภาพ อ่านง่าย ชัดเจน ใช้ประโยคกระชับแบบคนทำงานมืออาชีพ"
    ),
    "corporate_memo": (
        "โทนภาษา: บันทึกข้อความองค์กรมาตรฐานกลุ่มบริษัทพูลผล (Poonphol Corporate Memo) — "
        "ใช้สำนวนภาษาหนังสือราชการ/องค์กรที่สุภาพ กระชับ คมชัด และเป็นธรรมชาติ เช่น "
        "'ตามที่บริษัทฯ ...', 'สืบเนื่องจากการประชุม...', 'จึงเรียนมาเพื่อพิจารณา', "
        "'ทั้งนี้ ให้มีผลตั้งแต่วันที่ ... เป็นต้นไป' (เมื่อเหมาะสม)"
    ),
    "executive": (
        "โทนภาษา: ทางการระดับผู้บริหาร (Executive) — มุ่งเน้นภาพรวมเชิงกลยุทธ์ ผลกระทบ ตัวชี้วัด และการตัดสินใจ"
    ),
    "team": (
        "โทนภาษา: สื่อสารภายในทีม (Team) — ชัดเจน ตรงไปตรงมา เน้นความเข้าใจร่วมกันและสิ่งที่ต้องลงมือทำ"
    ),
    "academic": (
        "โทนภาษา: วิชาการ (Academic) — ใช้ภาษาที่เป็นแบบแผน มีโครงสร้างเหตุและผล อ้างอิงข้อเท็จจริงอย่างรัดกุม"
    ),
}

POONPHOL_CORPORATE_WRITING_RULES = (
    "มาตรฐานการเขียนบันทึกข้อความองค์กร (Poonphol Group / กุ๊ก):\n"
    "1. ใช้ภาษาองค์กรไทยที่สุภาพ คมชัด เป็นธรรมชาติเหมือนผู้บริหารและทีมงานเขียนจริง เช่น "
    "'ตามที่บริษัทฯ ...', 'สืบเนื่องจากการประชุม...', 'จึงเรียนมาเพื่อพิจารณา', 'ทั้งนี้ ให้มีผลตั้งแต่วันที่ ... เป็นต้นไป' (เมื่อมีผลบังคับใช้)\n"
    "2. จัดโครงสร้างเป็นหัวข้อลำดับเลขชัดเจน (1., 2., 3., 3.1, 3.2) ใช้ย่อหน้า <p class=\"corp-indent\"> สำหรับเกริ่นนำ "
    "และใช้รายการย่อยที่มีคำนำหน้าตัวหนา เช่น <strong>ข้อจำกัด:</strong>, <strong>ข้อดี:</strong>, <strong>ข้อเสีย:</strong>, <strong>แนวทางดำเนินการ:</strong>\n"
    "3. ใช้ตาราง <table class=\"corp-table\"> สำหรับข้อมูลตัวเลข การเปรียบเทียบ หรือรายการงาน (Action Items)\n"
    "4. ต้องคงโครงสร้าง HTML ของเทมเพลตไว้ครบถ้วน ได้แก่ <div class=\"corp-letterhead\"> (รวม SVG โลโก้และ #NET ZERO TO SUSTAINABILITY), "
    "<div class=\"corp-doc-title\">, <div class=\"corp-date\"> (ใช้วันที่ไทย พ.ศ. ที่ระบุ), <table class=\"corp-meta-table\">, "
    "<div class=\"corp-subject-banner\">, และ <div class=\"corp-sign-block\"> (หรือ <div class=\"corp-sign-dual\">)\n"
    "5. ห้ามใช้คำฟุ่มเฟือยแบบ AI ห้ามใส่อีโมจิ และห้ามครอบผลลัพธ์ด้วย markdown code fence (```)"
)


def is_poonphol_template(template_name: Optional[str], template_html: Optional[str]) -> bool:
    name = (template_name or "").lower()
    html_s = (template_html or "").lower()
    return (
        "poonphol" in name
        or "กุ๊ก" in name
        or "corp-letterhead" in html_s
        or "net zero to sustainability" in html_s
    )


def ensure_poonphol_structure(
    html_str: str,
    title: str,
    author: str = "",
    date_th: Optional[str] = None,
    is_dual_sign: bool = False,
    branding: Optional[dict[str, Any]] = None,
) -> str:
    """Guarantee Poonphol corporate letterhead, Thai BE date, subject banner, and signature block."""
    out = (html_str or "").strip()
    b = branding or get_branding_settings()
    dt_th = date_th or now_thai_date_str()
    author_clean = html_lib.escape((author or "ผู้จัดทำเอกสาร").strip())
    title_clean = html_lib.escape((title or "บันทึกข้อความ").strip())
    banner_color = str(b.get("banner_color") or "#D6EEF8").strip()

    # Replace any leftover template placeholders
    out = out.replace("{{date_th}}", dt_th)
    out = out.replace("{{date}}", dt_th)
    out = out.replace("{{author}}", author_clean)
    out = out.replace("{{title}}", title_clean)

    # Prepend letterhead if LLM stripped it, or refresh existing letterhead with latest branding
    if "corp-letterhead" not in out:
        prefix_parts = [build_corporate_letterhead_html(b)]
        if "corp-doc-title" not in out:
            doc_heading = "รายงานสรุปการประชุมและผลการดำเนินงาน" if is_dual_sign else "บันทึก"
            prefix_parts.append(f'<div class="corp-doc-title">{doc_heading}</div>')
        if "corp-date" not in out:
            prefix_parts.append(f'<div class="corp-date">วันที่ {dt_th}</div>')
        if "corp-subject-banner" not in out:
            style_attr = f' style="background-color: {banner_color};"' if banner_color.upper() != "#D6EEF8" else ""
            prefix_parts.append(f'<div class="corp-subject-banner"{style_attr}>เรื่อง {title_clean}</div>')
        out = "\n".join(prefix_parts) + "\n" + out
    else:
        out = apply_branding_to_corporate_html(out, branding=b)

    # Ensure signature block exists
    if "corp-sign-block" not in out and "corp-sign-dual" not in out:
        if is_dual_sign:
            out += (
                '\n<div class="corp-sign-dual">'
                f'<div><p>ผู้จัดทำรายงาน</p><p style="margin-top:26px;">......................................................</p>'
                f'<p>({author_clean})</p><p>ตำแหน่ง / แผนก</p></div>'
                '<div><p>ผู้ตรวจสอบ / ผู้อนุมัติ</p><p style="margin-top:26px;">......................................................</p>'
                '<p>(......................................................)</p><p>ผู้อำนวยการฝ่าย / ผู้บริหาร</p></div>'
                '</div>'
            )
        else:
            out += (
                '\n<div class="corp-sign-block">'
                '<p>จึงเรียนมาเพื่อพิจารณา</p>'
                '<p style="margin-top:26px;">......................................................</p>'
                f'<p>({author_clean})</p>'
                '<p>ตำแหน่ง / แผนก</p>'
                '</div>'
            )

    return out

DEFAULT_SUMMARY_PROMPTS: dict[str, str] = {
    "executive": (
        "คุณคือบรรณาธิการและผู้เชี่ยวชาญด้านการสรุปเอกสารระดับผู้บริหาร "
        "จงสรุปเนื้อหาต่อไปนี้เป็นภาษาเดียวกับต้นฉบับ จัดโครงสร้างเป็น Markdown ที่ชัดเจน ได้แก่:\n"
        "# หัวข้อสรุปที่กระชับและสื่อความหมาย\n"
        "## ภาพรวมผู้บริหาร (Executive Overview)\n"
        "## ประเด็นสำคัญและรายละเอียดหลัก\n"
        "## ข้อเสนอแนะและแนวทางดำเนินการถัดไป"
    ),
    "bullets": (
        "คุณคือผู้ช่วยเรียบเรียงและสรุปเอกสารมืออาชีพ จงสรุปเนื้อหาต่อไปนี้เป็นประเด็นสำคัญ (Key Bullet Points) "
        "ในภาษาเดียวกับต้นฉบับ โดยจัดรูปแบบเป็น Markdown:\n"
        "# หัวข้อสรุป\n"
        "## สรุปใจความสำคัญ\n"
        "- ใช้ bullet points แยกหมวดหมู่ชัดเจน และใช้ **ตัวหนา** เน้นคำสำคัญหรือตัวเลขหลัก\n"
        "## รายละเอียดประกอบที่ควรทราบ"
    ),
    "meeting": (
        "คุณคือเลขานุการมืออาชีพ จงสรุปรายงานการประชุมจากเนื้อหาต่อไปนี้ในภาษาเดียวกับต้นฉบับเป็น Markdown:\n"
        "# รายงานการประชุม\n"
        "## 1. สาระสำคัญและประเด็นที่หารือ\n"
        "## 2. มติที่ประชุมและข้อสรุป\n"
        "## 3. รายการงานที่ต้องดำเนินการ (Action Items)\n"
        "สร้างตาราง Markdown ที่มีคอลัมน์ | งานที่ต้องทำ | ผู้รับผิดชอบ | กำหนดส่ง | "
        "(หากต้นฉบับไม่ระบุผู้รับผิดชอบหรือกำหนดส่ง ให้ใส่ 'รอระบุ')"
    ),
    "custom": (
        "คุณคือผู้ช่วยสรุปและเรียบเรียงเอกสารมืออาชีพ จงทำตามคำสั่งของผู้ใช้อย่างเคร่งครัด "
        "และจัดรูปแบบผลลัพธ์ด้วย Markdown ที่สะอาด อ่านง่าย พร้อมนำไปใช้งานในเอกสาร A4"
    ),
}

ASSIST_PROMPTS: dict[str, str] = {
    "formal": (
        "ปรับปรุงข้อความต่อไปนี้ให้เป็นภาษาทางการ สุภาพ เป็นมืออาชีพ และสละสลวยมากขึ้น "
        "โดยคงใจความเดิมครบถ้วน ห้ามใช้คำฟุ่มเฟือยแบบ AI ตอบเฉพาะข้อความที่ปรับปรุงแล้ว:"
    ),
    "expand": (
        "ขยายความข้อความต่อไปนี้ให้มีรายละเอียด ชัดเจน ครบถ้วน และมีโครงสร้างที่ดีขึ้น "
        "โดยคงแนวคิดหลักของต้นฉบับ ตอบเฉพาะเนื้อหาที่ขยายความแล้ว:"
    ),
    "shorten": (
        "สรุปและย่อข้อความต่อไปนี้ให้กระชับ ชัดเจน ได้ใจความสำคัญครบถ้วนที่สุด "
        "ตอบเฉพาะเนื้อหาที่ย่อแล้ว:"
    ),
    "translate_en": (
        "Translate the following text into natural, professional English while preserving "
        "its formatting and meaning. Output only the translated text:"
    ),
    "translate_th": (
        "แปลข้อความต่อไปนี้เป็นภาษาไทยที่เป็นธรรมชาติ สละสลวย และเป็นมืออาชีพ "
        "โดยคงโครงสร้างและความหมายเดิมไว้ครบถ้วน ตอบเฉพาะข้อความที่แปลแล้ว:"
    ),
    "action_items": (
        "สกัดรายการงานที่ต้องดำเนินการ (Action Items) จากข้อความต่อไปนี้ "
        "จัดเป็นตาราง Markdown (| รายการงาน | ผู้รับผิดชอบ | กำหนดส่ง |) หรือรายการ bullet ที่ชัดเจน:"
    ),
    "custom": (
        "ปฏิบัติตามคำสั่งของผู้ใช้กับข้อความต่อไปนี้อย่างแม่นยำ และตอบเฉพาะผลลัพธ์ที่พร้อมใช้งาน:"
    ),
}


FREEFORM_DEEP_CONTEXT_RULES = (
    "โหมดสรุปอิสระละเอียดตามบริบทจริง (Context-Driven Multi-Page Deep Summary — ไม่จำกัดเพียง 1 หน้า A4):\n"
    "1. วิเคราะห์เนื้อหาที่พูดคุยหรือระบุอยู่จริงในต้นฉบับ แล้วออกแบบหัวข้อหลัก (<h1>, <h2>, <h3>) ให้สอดคล้องกับเรื่องจริงที่เกิดขึ้น **ไม่ต้องบีบให้จบใน 1 หน้า A4** — หากต้นฉบับยาวหรือมีหลายประเด็น จงเขียนให้ละเอียดครบถ้วน 2–8+ หน้า A4 ได้ตามธรรมชาติ\n"
    "2. ห้ามยัดเยียดหัวข้อสำเร็จรูปที่ไม่เกี่ยวข้องกับต้นฉบับ และ**หากข้อมูลสำคัญส่วนใดไม่มั่นใจหรือฟังไม่ชัด ให้ครอบด้วย <span class=\"unsure\">...</span> และสรุปไว้ในกล่อง corp-review-box ท้ายเอกสาร**\n"
    "3. จัดรูปแบบให้อ่านง่ายเหมือนคนทำงานมืออาชีพสรุปจริง: แบ่งย่อหน้าเว้นบรรทัดชัดเจน คั่นส่วนสำคัญด้วย <hr> ใช้ <strong>ตัวหนา</strong> เน้นคำหลัก/ประเด็นหลัก ใช้ <u>ขีดเส้นใต้</u> เน้นกำหนดส่ง/มติ/ข้อผูกพันสำคัญ และใช้ <mark>ไฮไลต์</mark> เน้นตัวเลขหรือจุดชี้ขาดที่สำคัญที่สุด (พอเหมาะ 2–6 จุดต่อหน้า ไม่ไฮไลต์ทั้งย่อหน้า)\n"
    "4. สร้างตาราง (HTML Table) เฉพาะเมื่อต้นฉบับมีข้อมูลเชิงตัวเลข การเปรียบเทียบ หรือรายการงาน (Action Items) จริงเท่านั้น\n"
    "5. เขียนภาษาไทยให้คมชัด ลื่นไหล เป็นธรรมชาติ ห้ามเขียนคำขอโทษ ห้ามมีตัวอักษรภาษาจีน (CJK) และห้ามแต่งข้อเท็จจริงเพิ่ม"
)

GROQ_API_BASE = "https://api.groq.com/openai/v1"


def get_effective_ai_config() -> dict[str, str]:
    settings: dict[str, str] = {}
    try:
        settings = get_all_settings()
    except Exception:
        settings = {}

    base_url = (settings.get("ai_base_url") or AI_BASE_URL or "https://ai.nutthawut.dev/v1").strip().rstrip("/")
    api_key = (settings.get("ai_api_key") or AI_API_KEY or "").strip()
    model = (settings.get("ai_model") or AI_MODEL or "qwen2.5:7b").strip()
    ai_provider = (settings.get("ai_provider") or "ai_gateway").strip().lower()
    if ai_provider not in ("ai_gateway", "groq"):
        ai_provider = "ai_gateway"
    groq_api_key = (settings.get("groq_api_key") or "").strip()
    groq_llm_model = (settings.get("groq_llm_model") or "llama-3.3-70b-versatile").strip() or "llama-3.3-70b-versatile"
    groq_whisper_model = (settings.get("groq_whisper_model") or "whisper-large-v3-turbo").strip() or "whisper-large-v3-turbo"
    whisper_engine = (settings.get("whisper_engine") or "auto").strip().lower()
    if whisper_engine not in ("auto", "groq", "ai_gateway", "local"):
        whisper_engine = "auto"

    return {
        "base_url": base_url,
        "api_key": api_key,
        "model": model,
        "ai_provider": ai_provider,
        "groq_api_key": groq_api_key,
        "groq_llm_model": groq_llm_model,
        "groq_whisper_model": groq_whisper_model,
        "whisper_engine": whisper_engine,
        "prompt_executive": settings.get("prompt_executive") or DEFAULT_SUMMARY_PROMPTS["executive"],
        "prompt_bullets": settings.get("prompt_bullets") or DEFAULT_SUMMARY_PROMPTS["bullets"],
        "prompt_meeting": settings.get("prompt_meeting") or DEFAULT_SUMMARY_PROMPTS["meeting"],
        "prompt_custom": settings.get("prompt_custom") or DEFAULT_SUMMARY_PROMPTS["custom"],
    }


def _auth_headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


async def fetch_available_models(base_url: str, api_key: str, timeout: float = 10.0) -> list[str]:
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        resp = await client.get(f"{base_url}/models", headers=_auth_headers(api_key))
        resp.raise_for_status()
        data = resp.json()
    items = data.get("data") if isinstance(data, dict) else []
    models: list[str] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict) and item.get("id"):
                models.append(str(item["id"]))
            elif isinstance(item, str):
                models.append(item)
    return models


async def check_ai_gateway_health() -> dict[str, Any]:
    cfg = get_effective_ai_config()
    base_url = cfg["base_url"]
    api_key = cfg["api_key"]
    t0 = time.perf_counter()
    try:
        models = await fetch_available_models(base_url, api_key, timeout=8.0)
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "ok": True,
            "status": "ok",
            "base_url": base_url,
            "default_model": cfg["model"],
            "models_count": len(models),
            "models": models[:20],
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "ok": False,
            "status": "error",
            "base_url": base_url,
            "default_model": cfg["model"],
            "models_count": 0,
            "models": [],
            "latency_ms": latency_ms,
            "error": str(exc),
        }


# ==================== Groq TPM-aware Token Budget Scheduler ====================
# Groq on_demand tier: 8,000 tokens/minute PER MODEL and any single request whose input exceeds
# the limit is rejected with HTTP 413. Thai text costs ~1 token per ~2 chars on gpt-oss tokenizers.
GROQ_TPM_LIMIT = 8000
GROQ_SAFE_INPUT_TOKENS = 6800
_THAI_CHAR_RE = re.compile(r"[\u0E00-\u0E7F]")
_THINK_BLOCK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)


def estimate_tokens(text: str) -> int:
    s = text or ""
    if not s:
        return 0
    thai = len(_THAI_CHAR_RE.findall(s))
    other = len(s) - thai
    return int(thai / 1.9 + other / 3.5) + 4


def _messages_tokens(messages: list[dict[str, str]]) -> int:
    return sum(estimate_tokens(str(m.get("content") or "")) + 6 for m in messages)


class _GroqTokenBudget:
    """Sliding 60s window token accounting per Groq model bucket (single-process, event-loop safe)."""

    def __init__(self, limit: int = GROQ_TPM_LIMIT) -> None:
        self.limit = limit
        self.events: dict[str, deque[list[float]]] = {}
        self.cooldown_until: dict[str, float] = {}

    def _prune(self, model: str, now: float) -> deque[list[float]]:
        dq = self.events.setdefault(model, deque())
        while dq and now - dq[0][0] >= 60.0:
            dq.popleft()
        return dq

    def _used(self, model: str, now: float) -> int:
        return int(sum(e[1] for e in self._prune(model, now)))

    def _wait_needed(self, model: str, need: int, now: float) -> float:
        cd = max(0.0, self.cooldown_until.get(model, 0.0) - now)
        dq = self._prune(model, now)
        used = sum(e[1] for e in dq)
        if used + need <= self.limit:
            return cd
        freed = 0.0
        for ts, tok in dq:
            freed += tok
            if used - freed + need <= self.limit:
                return max(cd, (ts + 60.0) - now + 0.3)
        return max(cd, 60.0)

    async def acquire(self, candidates: list[str], need: int, max_wait: float = 90.0) -> Optional[tuple[str, list[float]]]:
        need = max(1, min(int(need), self.limit))
        waited = 0.0
        while True:
            now = time.monotonic()
            best_model = ""
            best_wait = 1e9
            for m in candidates:
                w = self._wait_needed(m, need, now)
                if w <= 0.0:
                    entry = [now, float(need)]
                    self._prune(m, now).append(entry)
                    return m, entry
                if w < best_wait:
                    best_wait, best_model = w, m
            if not best_model or waited + best_wait > max_wait:
                return None
            step = min(best_wait, 8.0)
            await asyncio.sleep(step)
            waited += step

    def settle(self, entry: list[float], actual_tokens: int) -> None:
        if actual_tokens and actual_tokens > 0:
            entry[1] = float(actual_tokens)

    def penalize(self, model: str, seconds: float) -> None:
        self.cooldown_until[model] = max(self.cooldown_until.get(model, 0.0), time.monotonic() + max(1.0, seconds))


_GROQ_BUDGET = _GroqTokenBudget()


def _retry_after_seconds(resp: Optional[httpx.Response], default: float = 6.0) -> float:
    if resp is None:
        return default
    ra = resp.headers.get("retry-after")
    if ra:
        try:
            return float(ra)
        except ValueError:
            pass
    m = re.search(r"try again in ([\d\.]+)\s*(ms|s)", resp.text or "", re.IGNORECASE)
    if m:
        val = float(m.group(1))
        return val / 1000.0 if m.group(2).lower() == "ms" else val
    return default


async def call_ai_chat(
    messages: list[dict[str, str]],
    model: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: int = 2560,
    reasoning_effort: Optional[str] = None,
) -> dict[str, Any]:
    cfg = get_effective_ai_config()
    base_url = cfg["base_url"]
    api_key = cfg["api_key"]
    target_model = (model or cfg["model"] or "qwen2.5:7b").strip()
    headers = _auth_headers(api_key)

    async def _post_chat_to(
        endpoint_base: str,
        req_headers: dict[str, str],
        model_name: str,
        extra: Optional[dict[str, Any]] = None,
    ) -> tuple[str, float, int]:
        t0 = time.perf_counter()
        payload: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if extra:
            payload.update(extra)
        async with httpx.AsyncClient(timeout=240.0, follow_redirects=True) as client:
            resp = await client.post(
                f"{endpoint_base}/chat/completions",
                headers=req_headers,
                json=payload,
            )
            resp.raise_for_status()
            body = resp.json()
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        choices = body.get("choices") or []
        if not choices:
            raise RuntimeError("AI endpoint returned empty choices")
        msg = choices[0].get("message") or {}
        content = _THINK_BLOCK_RE.sub("", (msg.get("content") or "")).strip()
        if not content:
            raise RuntimeError("AI endpoint returned empty content")
        usage = body.get("usage") or {}
        total_tokens = int(usage.get("total_tokens") or 0)
        return content, latency_ms, total_tokens

    # Direct Groq Cloud routing when ai_provider == "groq" and groq_api_key is configured
    if cfg.get("ai_provider") == "groq" and cfg.get("groq_api_key"):
        groq_model = (model or cfg.get("groq_llm_model") or "openai/gpt-oss-120b").strip()
        if groq_model.lower().startswith("groq/"):
            groq_model = groq_model[5:].strip()
        if groq_model.lower() in ("qwen2.5:7b", "qwen2.5-7b", "qwen2.5:1.5b", ""):
            groq_model = (cfg.get("groq_llm_model") or "openai/gpt-oss-120b").strip()
            if groq_model.lower().startswith("groq/"):
                groq_model = groq_model[5:].strip()
        groq_headers = _auth_headers(cfg["groq_api_key"])
        groq_candidates = [groq_model]
        for alt in ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"):
            if alt not in groq_candidates:
                groq_candidates.append(alt)

        input_tokens = _messages_tokens(messages)
        if input_tokens <= GROQ_SAFE_INPUT_TOKENS:
            # Reserve input + a realistic slice of the output so concurrent calls never burst past 8K TPM
            need = input_tokens + min(max_tokens, 1800)
            dead: set[str] = set()
            for _ in range(8):
                alive = [c for c in groq_candidates if c not in dead]
                if not alive:
                    break
                pick = await _GROQ_BUDGET.acquire(alive, need, max_wait=95.0)
                if not pick:
                    break
                gm, entry = pick
                extra: dict[str, Any] = {}
                if gm.startswith("openai/gpt-oss"):
                    extra["reasoning_effort"] = reasoning_effort or "medium"
                try:
                    content, latency_ms, used_tok = await _post_chat_to(GROQ_API_BASE, groq_headers, gm, extra)
                    _GROQ_BUDGET.settle(entry, used_tok)
                    return {
                        "content": content,
                        "model_used": f"groq/{gm}",
                        "latency_ms": latency_ms,
                    }
                except httpx.HTTPStatusError as h_exc:
                    code = h_exc.response.status_code if h_exc.response is not None else 0
                    if code == 401:
                        break
                    if code == 429:
                        _GROQ_BUDGET.penalize(gm, _retry_after_seconds(h_exc.response))
                        continue
                    if code == 413:
                        break
                    dead.add(gm)
                    continue
                except Exception:
                    dead.add(gm)
                    continue
        # Automatically fall back to ai.nutthawut.dev (Colab GPU qwen2.5:7b) if all Groq buckets are unavailable
        if target_model.lower().startswith(("openai/", "qwen/", "llama-3.", "groq/")):
            target_model = cfg.get("gateway_model") or "qwen2.5:7b"

    async def _post_chat(model_name: str) -> tuple[str, float, int]:
        return await _post_chat_to(base_url, headers, model_name)

    last_err: Optional[Exception] = None
    for attempt in range(2):
        try:
            content, latency_ms, _ = await _post_chat(target_model)
            return {
                "content": content,
                "model_used": target_model,
                "latency_ms": latency_ms,
            }
        except Exception as exc:
            last_err = exc
            if attempt == 0:
                continue

    try:
        available = await fetch_available_models(base_url, api_key, timeout=10.0)
        fallback_candidates = [m for m in available if m != target_model]
        if fallback_candidates:
            fb_model = fallback_candidates[0]
            content, latency_ms, _ = await _post_chat(fb_model)
            return {
                "content": content,
                "model_used": fb_model,
                "latency_ms": latency_ms,
            }
    except Exception as fb_exc:
        last_err = fb_exc

    raise RuntimeError(f"AI Gateway request failed: {last_err}")


PPG_CONTEXT_MEETING_RULES = (
    "รูปแบบรายงานบันทึกการประชุมองค์กร (PPG — Poonphol Group / กุ๊ก) ระดับผู้บริหาร ที่พร้อมนำไปพิมพ์/ส่งงานได้จริงทันที:\n"
    "1. **สรุปผู้บริหาร (Executive Highlights):** เริ่มด้วย <div class=\"corp-exec-box\"><strong>สาระสำคัญสำหรับผู้บริหาร (Executive Highlights)</strong><ul>...</ul></div> 3–5 ข้อที่คมชัด อ่านจบใน 30 วินาทีแล้วเข้าใจภาพรวมทั้งหมด\n"
    "2. **เลือกเครื่องมือสื่อสารที่เหมาะสมที่สุดเองอย่างชาญฉลาด (Smart Visual Presentation):**\n"
    "   - **การ์ดตัวเลขสำคัญ (KPI Strip):** หากในเนื้อหามีตัวเลขเด่น 2–4 ค่า (เช่น ต้นทุน ประหยัด % เป้าหมาย งบประมาณ) ให้สร้างบล็อก:\n"
    "     <div class=\"corp-kpi-row\"><div class=\"corp-kpi-card\"><div class=\"corp-kpi-val\">15%</div><div class=\"corp-kpi-lbl\">เป้าหมายลดต้นทุน</div></div>...</div>\n"
    "   - **กราฟเปรียบเทียบอัตโนมัติ (Auto SVG Chart):** หากมีข้อมูลตัวเลขเปรียบเทียบตั้งแต่ 2–8 รายการ (เช่น ก่อน vs หลัง, เปรียบเทียบต้นทุน/ปริมาณ/ความชื้น/เปอร์เซ็นต์แต่ละทางเลือก) ให้แทรกแท็กข้อมูลกราฟ JSON (ระบบจะแปลงเป็นกราฟ SVG คมชัดให้อัตโนมัติ):\n"
    "     <div class=\"corp-chart\" data-chart='{\"type\":\"hbar\",\"title\":\"ชื่อกราฟภาษาไทย\",\"unit\":\"หน่วย เช่น ลบ./เดือน หรือ %\",\"items\":[{\"label\":\"รายการ 1\",\"value\":2.4},{\"label\":\"รายการ 2\",\"value\":2.04}]}'></div>\n"
    "     (ใช้ type \"hbar\" สำหรับเปรียบเทียบแนวนอนชื่อยาว หรือ \"bar\" สำหรับกราฟแท่งแนวตั้ง — ใส่เฉพาะตัวเลขจริงจากต้นฉบับเท่านั้น ห้ามเมคตัวเลข)\n"
    "   - **ตารางเปรียบเทียบ / Action Items:** ใช้ <table class=\"corp-table\"><thead><tr><th>...</th></tr></thead><tbody>...</tbody></table> สำหรับเปรียบเทียบทางเลือก สเปก ข้อดี/ข้อเสีย หรือตารางแผนงาน (ลำดับ | ประเด็น / งานที่ต้องดำเนินการ | ผู้รับผิดชอบ | กำหนดเวลา | สถานะ)\n"
    "3. **ความละเอียดและรองรับรายงานหลายหน้า A4 (Multi-Page Exhaustive Report — ไม่ยึดติด 1 หน้า):**\n"
    "   - **ห้ามบีบเนื้อหาให้จบใน 1 หน้า A4 เด็ดขาด** — หากต้นฉบับหรือการประชุมมีรายละเอียดมาก จงเขียนรายงานฉบับสมบูรณ์แบบ **หลายหน้า (2–8+ หน้า A4)** แยกหัวข้อ (<h2>1. ...</h2>, <h2>2. ...</h2>, ...) ตามลำดับและบริบทจริงที่พูดคุยอย่างละเอียดครบถ้วน\n"
    "   - **การจัดรูปแบบให้อ่านง่ายเหมือนคนสรุปจริง:** แบ่งหัวข้อหลัก <h2> และหัวข้อย่อย <h3> เป็นลำดับชั้นชัดเจน (ระบบจะใส่เลข 1., 1.1, 1.2, 2., 2.1 ให้อัตโนมัติ) เว้นระยะย่อหน้าให้สบายตา ใช้เส้นคั่น <hr> แบ่งช่วงหัวข้อหลักใหญ่ ใช้ <strong>ตัวหนา</strong> เน้นคำหลักและชื่อผู้รับผิดชอบ ใช้ <u>ขีดเส้นใต้</u> เน้นมติที่ประชุม/กำหนดเวลาสำคัญ และใช้ <mark>ไฮไลต์สีเหลืองอ่อน</mark> (หรือ <mark class=\"hl-green\">ไฮไลต์เขียว</mark> สำหรับผลลัพธ์เชิงบวก) เน้นตัวเลขและข้อสรุปชี้ขาดอย่างมีระดับ (2–5 จุดต่อหน้า ไม่ไฮไลต์ทั้งประโยคยาว) **ห้ามเขียนคำนำซ้ำๆ หน้าทุกข้อย่อยในรายการเดียวกัน** (เช่น ห้ามขึ้นต้นทุกข้อด้วย 'ประเด็นปัญหา:' หรือ 'Action Item:' ซ้ำกันทุกบรรทัด ให้เขียนใจความหรือหัวข้อย่อยเฉพาะของแต่ละข้อเลย)\n"
    "   - **กฎความแม่นยำ:** ห้ามเดา ห้ามแต่งเติม จุดสำคัญที่ไม่มั่นใจ (ชื่อ/ตัวเลข/กำหนดเวลา/ศัพท์เทคนิคที่ฟังไม่ชัด) ให้ครอบด้วย <span class=\"unsure\" title=\"เหตุผล\">...</span> "
    "และรวบรวมไว้ใน <div class=\"corp-review-box\"><strong>ประเด็นที่ควรตรวจสอบ (AI ไม่มั่นใจ)</strong><ul>...</ul></div> ก่อนตาราง Action Items/ท้ายเอกสาร "
    "(ถ้าไม่มีจุดไม่มั่นใจก็ไม่ต้องใส่กล่องนี้) ส่วนเสียงรบกวน/คำไร้ความหมายให้ตัดทิ้งได้\n"
    "   - ห้ามใช้อีโมจิ ห้ามใช้สำนวนแชทบอท (ไม่ต้องสร้างหัวกระดาษโลโก้หรือบล็อกลายเซ็นเอง ระบบจะประกอบหัวกระดาษ PPG และบล็อกลงนามให้อัตโนมัติ)\n"
    "4. ส่งคืนเป็น HTML สะอาดเท่านั้น (ไม่ใส่ <html>, <head>, <body> และไม่ใส่ ```html)"
)


def _render_single_chart_svg(spec: dict[str, Any]) -> str:
    """Render a clean, print-exact Poonphol-styled inline SVG chart from LLM JSON spec."""
    items = spec.get("items") or []
    if not isinstance(items, list) or len(items) < 2:
        return ""
    parsed_items: list[tuple[str, float]] = []
    for it in items[:8]:
        if not isinstance(it, dict):
            continue
        lbl = str(it.get("label") or "").strip()
        try:
            val = float(str(it.get("value")).replace(",", "").replace("%", "").strip())
        except Exception:
            continue
        if lbl:
            parsed_items.append((lbl[:36], val))
    if len(parsed_items) < 2:
        return ""

    title = html_lib.escape(str(spec.get("title") or "แผนภูมิเปรียบเทียบข้อมูล").strip())
    unit = html_lib.escape(str(spec.get("unit") or "").strip())
    ctype = str(spec.get("type") or "hbar").strip().lower()
    palette = ["#007A5E", "#0284C7", "#C9A227", "#0F766E", "#2563EB", "#D97706", "#059669", "#4F46E5"]
    max_val = max((abs(v) for _, v in parsed_items), default=1.0) or 1.0

    def _fmt_num(v: float) -> str:
        return f"{int(v):,}" if float(v).is_integer() else f"{v:,.2f}".rstrip("0").rstrip(".")

    if ctype == "bar" and len(parsed_items) <= 6:
        width = 620
        height = 240
        pad_l, pad_r, pad_t, pad_b = 34, 24, 34, 48
        plot_w = width - pad_l - pad_r
        plot_h = height - pad_t - pad_b
        n = len(parsed_items)
        slot = plot_w / n
        bar_w = min(64, slot * 0.56)
        bars_svg = []
        base_y = pad_t + plot_h
        bars_svg.append(f'<line x1="{pad_l}" y1="{base_y}" x2="{width - pad_r}" y2="{base_y}" stroke="#CBD5E1" stroke-width="1"/>')
        for idx, (lbl, val) in enumerate(parsed_items):
            bh = max(4.0, (max(0.0, val) / max_val) * (plot_h - 14))
            x = pad_l + idx * slot + (slot - bar_w) / 2
            y = base_y - bh
            col = palette[idx % len(palette)]
            val_txt = html_lib.escape(f"{_fmt_num(val)}{(' ' + unit) if unit and len(unit) <= 6 else ''}")
            short_lbl = html_lib.escape(lbl[:16] + ("…" if len(lbl) > 16 else ""))
            bars_svg.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="4" fill="{col}"/>'
                f'<text x="{x + bar_w / 2:.1f}" y="{y - 6:.1f}" text-anchor="middle" font-family="Prompt, sans-serif" font-size="11" font-weight="600" fill="#18181B">{val_txt}</text>'
                f'<text x="{x + bar_w / 2:.1f}" y="{base_y + 18:.1f}" text-anchor="middle" font-family="Prompt, sans-serif" font-size="10.5" fill="#3F3F46">{short_lbl}</text>'
            )
        svg_body = "".join(bars_svg)
        subtitle = f'<span class="corp-chart-unit">หน่วย: {unit}</span>' if unit else ""
        return (
            f'<div class="corp-chart-card" contenteditable="false">'
            f'<div class="corp-chart-head"><strong>{title}</strong>{subtitle}</div>'
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="100%" style="max-width:{width}px;height:auto;display:block;margin:0 auto;">{svg_body}</svg>'
            f'</div>'
        )

    row_h = 34
    width = 640
    height = 22 + len(parsed_items) * row_h + 10
    lbl_w = 195
    val_w = 100
    bar_area = width - lbl_w - val_w - 20
    rows_svg = []
    for idx, (lbl, val) in enumerate(parsed_items):
        y = 14 + idx * row_h
        bw = max(6.0, (max(0.0, val) / max_val) * bar_area)
        col = palette[idx % len(palette)]
        safe_lbl = html_lib.escape(lbl[:24] + ("…" if len(lbl) > 24 else ""))
        val_txt = html_lib.escape(f"{_fmt_num(val)}{(' ' + unit) if unit else ''}")
        rows_svg.append(
            f'<text x="{lbl_w - 10}" y="{y + 15}" text-anchor="end" font-family="Prompt, sans-serif" font-size="11.5" fill="#27272A">{safe_lbl}</text>'
            f'<rect x="{lbl_w}" y="{y + 3}" width="{bar_area}" height="17" rx="4" fill="#F1F5F9"/>'
            f'<rect x="{lbl_w}" y="{y + 3}" width="{bw:.1f}" height="17" rx="4" fill="{col}"/>'
            f'<text x="{lbl_w + bw + 8:.1f}" y="{y + 15}" font-family="Prompt, sans-serif" font-size="11" font-weight="600" fill="#18181B">{val_txt}</text>'
        )
    subtitle = f'<span class="corp-chart-unit">หน่วย: {unit}</span>' if unit else ""
    return (
        f'<div class="corp-chart-card" contenteditable="false">'
        f'<div class="corp-chart-head"><strong>{title}</strong>{subtitle}</div>'
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="100%" style="max-width:{width}px;height:auto;display:block;margin:0 auto;">{"".join(rows_svg)}</svg>'
        f'</div>'
    )


def render_embedded_charts_to_svg(html_str: str) -> str:
    """Convert any <div class="corp-chart" data-chart='...'></div> emitted by LLM into crisp inline SVG charts."""
    if not html_str or "corp-chart" not in html_str:
        return html_str

    pattern = re.compile(
        r'<div[^>]*class="[^"]*corp-chart[^"]*"[^>]*data-chart=(?:"([^"]+)"|\'([^\']+)\')[^>]*>.*?</div>',
        re.IGNORECASE | re.DOTALL,
    )

    def _repl(match: re.Match[str]) -> str:
        raw_json = html_lib.unescape(match.group(1) or match.group(2) or "").strip()
        if not raw_json:
            return ""
        try:
            spec = json.loads(raw_json)
            if isinstance(spec, dict):
                svg_html = _render_single_chart_svg(spec)
                if svg_html:
                    return svg_html
        except Exception:
            pass
        return ""

    return pattern.sub(_repl, html_str)


def append_web_reference_box(html_str: str, web_sources: Optional[list[dict[str, str]]]) -> str:
    """Guarantee a verified reference box when web enrichment ran but the LLM omitted it."""
    if not web_sources or "corp-web-ref" in (html_str or ""):
        return html_str
    items: list[str] = []
    for s in web_sources:
        title = html_lib.escape(str(s.get("title") or "").strip())
        src = html_lib.escape(str(s.get("source") or "").strip())
        url = str(s.get("url") or "").strip()
        if not title:
            continue
        if url.startswith("http"):
            safe_url = html_lib.escape(url, quote=True)
            items.append(f'<li><strong>{title}</strong> — {src} (<a href="{safe_url}" target="_blank" rel="noopener">{safe_url}</a>)</li>')
        else:
            items.append(f"<li><strong>{title}</strong> — {src}</li>")
    if not items:
        return html_str
    box = (
        '<div class="corp-web-ref"><strong>ข้อมูลอ้างอิงเพิ่มเติมจากแหล่งภายนอก (Verified Reference)</strong>'
        f"<ul>{''.join(items)}</ul></div>"
    )
    return f"{html_str}\n{box}"


async def fetch_verified_web_enrichment(
    title: str,
    text: str,
    max_sources: int = 5,
) -> list[dict[str, str]]:
    """Multi-source verified research engine: Wikipedia (TH + EN REST Summaries) + DuckDuckGo Instant/Web."""
    raw_seed = f"{title or ''}\n{(text or '')[:2400]}".strip()
    if not raw_seed:
        return []

    # Ask LLM to extract up to 3 high-signal factual/technical search queries (Thai + English terms)
    queries: list[str] = []
    try:
        q_res = await call_ai_chat(
            [
                {
                    "role": "system",
                    "content": (
                        "สกัดคำค้นหาสั้นๆ คมชัด 2–3 คำค้น (บรรทัดละ 1 คำค้น ไม่มีเลขข้อ ไม่มีเครื่องหมายคำพูด) "
                        "สำหรับค้นหาข้อมูลอ้างอิงทางวิชาการ มาตรฐานอุตสาหกรรม กฎหมาย หรือศัพท์เทคนิคที่ปรากฏในเนื้อหานี้จากอินเทอร์เน็ต "
                        "ให้เลือกเฉพาะคำสำคัญ/มาตรฐาน/ตัวย่อที่ชัดเจนจริง (ใส่ได้ทั้งภาษาไทยและภาษาอังกฤษถ้าเป็นศัพท์เทคนิค เช่น T-VER, ISO 14064, Palm Kernel Shell)"
                    ),
                },
                {"role": "user", "content": raw_seed[:2200]},
            ],
            temperature=0.05,
            max_tokens=120,
        )
        for ln in (q_res.get("content") or "").splitlines():
            q = re.sub(r"^[\d\.\-\*\•\s\"']+", "", ln).strip().strip("\"'")
            if 3 <= len(q) <= 85 and q not in queries:
                queries.append(q)
            if len(queries) >= 3:
                break
    except Exception:
        pass

    if not queries and title and len(title.strip()) >= 4:
        clean_t = re.sub(r"^(สรุปเสียง:|สรุปไฟล์:|สรุปเว็บ:|สรุป:)\s*", "", title.strip())
        if len(clean_t) >= 4:
            queries.append(clean_t[:70])

    if not queries:
        return []

    sources: list[dict[str, str]] = []
    seen_keys: set[str] = set()
    wiki_headers = {"User-Agent": "SarupAI/4.1 (https://sarup.nutthawut.dev; contact@nutthawut.dev)"}
    web_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "th-TH,th;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    seed_lower = raw_seed.lower()

    def _add_source(source_label: str, item_title: str, snippet: str, url: str = "", query_hint: str = "") -> None:
        t = html_lib.unescape(re.sub(r"<[^>]+>", "", item_title or "")).strip()
        s = html_lib.unescape(re.sub(r"<[^>]+>", "", snippet or "")).strip()
        s = re.sub(r"\s+", " ", s)
        key = re.sub(r"\s+", " ", t.lower())
        if not t or len(s) < 30 or key in seen_keys or len(sources) >= max_sources:
            return
        # Relevance guard: require at least one meaningful token from query_hint or seed to match title+snippet
        hay = f"{t} {s}".lower()
        q_tokens = [tok for tok in re.findall(r"[a-z0-9ก-๛]{3,}", (query_hint or "").lower()) if tok not in ("the", "and", "for", "การ", "ความ", "ของ", "และ")]
        if q_tokens and not any(tok in hay for tok in q_tokens):
            return
        # Extra guard: title must not be a completely unrelated topic (e.g. "Ver sacrum" from "T-VER")
        if query_hint and re.search(r"[a-z]{2,}", query_hint.lower()):
            exact_acronyms = re.findall(r"\b[a-z0-9]{2,}-[a-z0-9]{2,}\b|\biso\s*\d+\b", query_hint.lower())
            if exact_acronyms and not any(ac in hay for ac in exact_acronyms) and not any(w in seed_lower for w in re.findall(r"[a-z]{4,}", t.lower())):
                return
        seen_keys.add(key)
        sources.append(
            {
                "source": source_label,
                "title": t[:150],
                "snippet": s[:520],
                "url": (url or "").strip()[:300],
            }
        )

    def _unwrap_ddg_url(raw_href: str) -> str:
        href = html_lib.unescape((raw_href or "").strip())
        if "uddg=" in href:
            try:
                qs = parse_qs(urlparse(href).query)
                if qs.get("uddg"):
                    return unquote(qs["uddg"][0])
            except Exception:
                pass
        if href.startswith("//"):
            return "https:" + href
        return href if href.startswith("http") else ""

    async def _search_wikipedia(client: httpx.AsyncClient, lang: str, q: str) -> None:
        label = "Wikipedia (TH)" if lang == "th" else "Wikipedia (EN)"
        try:
            resp = await client.get(
                f"https://{lang}.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": q,
                    "srlimit": 2,
                    "format": "json",
                    "utf8": 1,
                },
                headers=wiki_headers,
            )
            if resp.status_code != 200:
                return
            hits = ((resp.json() or {}).get("query") or {}).get("search") or []
            for h in hits[:2]:
                page_title = str(h.get("title") or "").strip()
                if not page_title:
                    continue
                # Fetch rich authoritative summary from Wikipedia REST API
                extract = ""
                page_url = f"https://{lang}.wikipedia.org/wiki/{quote(page_title.replace(' ', '_'))}"
                try:
                    sum_resp = await client.get(
                        f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(page_title.replace(' ', '_'))}",
                        headers=wiki_headers,
                    )
                    if sum_resp.status_code == 200:
                        sdata = sum_resp.json() or {}
                        extract = str(sdata.get("extract") or "").strip()
                        page_url = (
                            ((sdata.get("content_urls") or {}).get("desktop") or {}).get("page")
                            or page_url
                        )
                except Exception:
                    pass
                snippet = extract or str(h.get("snippet") or "")
                _add_source(label, page_title, snippet, page_url, query_hint=q)
        except Exception:
            pass

    async with httpx.AsyncClient(timeout=8.5, follow_redirects=True) as client:
        # 1. Parallel Thai + English Wikipedia REST Summary lookups (highest factual confidence)
        wiki_tasks = []
        for q in queries[:3]:
            wiki_tasks.append(_search_wikipedia(client, "th", q))
            # Also query EN Wikipedia if query contains Latin/technical acronyms or as backup
            if re.search(r"[A-Za-z]{2,}", q):
                wiki_tasks.append(_search_wikipedia(client, "en", q))
        if wiki_tasks:
            await asyncio.gather(*wiki_tasks, return_exceptions=True)

        # 2. DuckDuckGo Instant Answer API (fast structured factual definitions)
        if len(sources) < max_sources:
            for q in queries[:2]:
                if len(sources) >= max_sources:
                    break
                try:
                    r = await client.get(
                        "https://api.duckduckgo.com/",
                        params={"q": q, "format": "json", "no_html": 1, "skip_disambig": 1},
                        headers=web_headers,
                    )
                    if r.status_code == 200:
                        d = r.json() or {}
                        abs_txt = str(d.get("AbstractText") or "").strip()
                        abs_src = str(d.get("AbstractSource") or "DuckDuckGo").strip()
                        abs_url = str(d.get("AbstractURL") or "").strip()
                        heading = str(d.get("Heading") or q).strip()
                        if abs_txt:
                            _add_source(f"Verified ({abs_src})", heading, abs_txt, abs_url, query_hint=q)
                except Exception:
                    pass

        # 3. DuckDuckGo HTML Web Search with unwrapped real URLs
        if len(sources) < max_sources:
            for q in queries[:2]:
                if len(sources) >= max_sources:
                    break
                try:
                    resp = await client.post(
                        "https://html.duckduckgo.com/html/",
                        data={"q": q, "kl": "th-th"},
                        headers=web_headers,
                    )
                    if resp.status_code == 200:
                        html_txt = resp.text
                        blocks = re.findall(
                            r'<a[^>]*class="result__a"[^>]*href="([^"]*)"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</(?:a|div)>',
                            html_txt,
                            re.DOTALL | re.IGNORECASE,
                        )
                        for raw_href, raw_t, raw_s in blocks[:3]:
                            real_url = _unwrap_ddg_url(raw_href)
                            domain = urlparse(real_url).netloc.replace("www.", "") if real_url else "Web"
                            _add_source(f"Web ({domain})", raw_t, raw_s, real_url, query_hint=q)
                except Exception:
                    pass

    return sources[:max_sources]


def build_summary_system_prompt(
    mode: str,
    detail_level: str = "deep",
    tone: str = "human_natural",
    custom_prompt: str = "",
    template_html: Optional[str] = None,
    template_name: Optional[str] = None,
    cfg: Optional[dict[str, str]] = None,
    date_th: Optional[str] = None,
    author: Optional[str] = None,
    ppg_context_mode: bool = False,
    web_sources: Optional[list[dict[str, str]]] = None,
) -> str:
    cfg = cfg or get_effective_ai_config()
    dt_th = date_th or now_thai_date_str()
    author_name = (author or "ผู้จัดทำเอกสาร").strip()
    is_corp = tone == "corporate_memo" or is_poonphol_template(template_name, template_html)

    base_prompt = cfg.get(f"prompt_{mode}") or cfg["prompt_executive"]
    detail_guide = DETAIL_LEVEL_GUIDES.get(detail_level, DETAIL_LEVEL_GUIDES["deep"])
    effective_tone = "corporate_memo" if ((is_corp or ppg_context_mode) and tone == "human_natural") else tone
    tone_guide = TONE_GUIDES.get(effective_tone, TONE_GUIDES["human_natural"])

    sections = [
        base_prompt,
        f"บริบทวันที่ปัจจุบัน: {dt_th} | ผู้จัดทำเอกสาร: {author_name}",
        detail_guide,
        tone_guide,
        HUMAN_WRITING_RULES,
    ]

    if ppg_context_mode and not template_html:
        sections.append(PPG_CONTEXT_MEETING_RULES)
    elif is_corp:
        sections.append(POONPHOL_CORPORATE_WRITING_RULES)
    elif not template_html:
        sections.append(FREEFORM_DEEP_CONTEXT_RULES)

    if template_html:
        tpl_label = template_name or "เทมเพลตที่ผู้ใช้เลือก"
        tpl_prepared = (
            template_html.replace("{{date_th}}", dt_th)
            .replace("{{date}}", dt_th)
            .replace("{{author}}", author_name)
        )[:9000]
        sections.append(
            f"ข้อกำหนดด้านโครงสร้างเทมเพลต (สำคัญมาก — ต้องยึดตามเทมเพลต '{tpl_label}'):\n"
            "จงเติมเนื้อหาที่สรุปได้ลงในโครงสร้าง หัวข้อ ลำดับส่วน และคอลัมน์ตารางของเทมเพลต HTML ด้านล่างนี้ให้ครบถ้วน "
            "แทนที่ข้อความตัวอย่างและตัวแปร {{title}} ด้วยข้อมูลจริงจากต้นฉบับ (หากหัวข้อใดไม่มีข้อมูลในต้นฉบับให้ระบุ 'ไม่ระบุในต้นฉบับ') "
            "และส่งคืนเป็น HTML ที่สะอาด (โดยคง class ของเทมเพลตไว้ครบถ้วน และไม่ต้องใส่แท็ก <html> หรือ <body>):\n\n"
            f"{tpl_prepared}"
        )

    if web_sources:
        ref_lines = [
            f"- [{s['source']}] {s['title']}" + (f" ({s['url']})" if s.get("url") else "") + f": {s['snippet']}"
            for s in web_sources
        ]
        sections.append(
            "ข้อมูลอ้างอิงเพิ่มเติมที่ค้นพบจากอินเทอร์เน็ต (เปิดโหมดเสริมข้อมูลอ้างอิง):\n"
            "หลักการใช้ข้อมูลอ้างอิงนี้:\n"
            "1. ใช้เสริมคำอธิบายศัพท์เทคนิค มาตรฐาน กฎหมาย หรือบริบทประกอบ **เฉพาะส่วนที่มั่นใจ 100% ว่าตรงกับประเด็นในต้นฉบับจริงเท่านั้น** หากไม่ตรงหรือไม่แน่ใจ ห้ามนำมาใส่เด็ดขาด\n"
            "2. ห้ามแต่งเติมข้อเท็จจริงหรือมติการประชุมที่ไม่ได้พูดจริง\n"
            "3. ให้สรุปเฉพาะข้อมูลอ้างอิงที่เลือกนำมาใช้ไว้ในกล่อง <div class=\"corp-web-ref\"><strong>ข้อมูลอ้างอิงเพิ่มเติมจากแหล่งภายนอก (Verified Reference)</strong><ul>...</ul></div> ท้ายเอกสาร พร้อมระบุชื่อแหล่งอ้างอิงและลิงก์ (ถ้ามี)\n\n"
            + "\n".join(ref_lines)
        )

    if custom_prompt:
        sections.append(f"คำสั่งเพิ่มเติมจากผู้ใช้: {custom_prompt}")

    return "\n\n".join(sections)


def sanitize_thai_llm_output(html_str: str) -> str:
    """Strip stray CJK ideographs that Qwen models occasionally leak into Thai prose and clean fences."""
    s = (html_str or "").strip()
    if not s:
        return s
    s = re.sub(r"^```(?:html|markdown|md)?\s*\n?", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\n?```\s*$", "", s)
    # Remove stray CJK unified ideographs & CJK punctuation
    s = re.sub(r"[\u4e00-\u9fff\u3400-\u4dbf\u3000-\u303f\uff00-\uffef]+", "", s)
    s = render_embedded_charts_to_svg(s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def _clean_line_loops(line: str) -> str:
    s = re.sub(r"\s+", " ", (line or "")).strip()
    if not s:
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
    compact = s.replace(" ", "")
    if len(compact) >= 18 and (len(set(compact)) / float(len(compact))) < 0.16:
        return ""
    return s


def clean_transcript_for_summary(text: str) -> str:
    """Clean Whisper repetition loops and merge short [MM:SS] fragments into readable paragraphs."""
    raw = (text or "").strip()
    if not raw:
        return ""
    lines = raw.splitlines()
    ts_re = re.compile(r"^\[(\d{1,3}):(\d{2})\]\s*(.*)$")

    has_timestamps = sum(1 for ln in lines[:30] if ts_re.match(ln.strip())) >= 3
    if not has_timestamps:
        cleaned_lines: list[str] = []
        prev = ""
        for ln in lines:
            c = _clean_line_loops(ln)
            if not c or c == prev:
                continue
            prev = c
            cleaned_lines.append(c)
        return "\n".join(cleaned_lines).strip()

    paragraphs: list[str] = []
    buf: list[str] = []
    buf_start_ts = ""
    buf_start_sec = -1
    prev_body = ""

    def flush_buf() -> None:
        nonlocal buf, buf_start_ts
        if buf:
            prefix = f"{buf_start_ts} " if buf_start_ts else ""
            paragraphs.append(prefix + " ".join(buf))
            buf = []
            buf_start_ts = ""

    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            continue
        m = ts_re.match(stripped)
        if m:
            mins, secs, body = int(m.group(1)), int(m.group(2)), m.group(3)
            cur_sec = mins * 60 + secs
            cur_ts = f"[{mins:02d}:{secs:02d}]"
            cleaned_body = _clean_line_loops(body)
            if not cleaned_body or cleaned_body == prev_body:
                continue
            prev_body = cleaned_body
            if not buf:
                buf_start_ts = cur_ts
                buf_start_sec = cur_sec
            elif len(buf) >= 5 or (buf_start_sec >= 0 and (cur_sec - buf_start_sec) >= 120):
                flush_buf()
                buf_start_ts = cur_ts
                buf_start_sec = cur_sec
            buf.append(cleaned_body)
        else:
            cleaned_body = _clean_line_loops(stripped)
            if not cleaned_body or cleaned_body == prev_body:
                continue
            prev_body = cleaned_body
            buf.append(cleaned_body)
            if len(buf) >= 5:
                flush_buf()

    flush_buf()
    return "\n\n".join(paragraphs).strip()


def _chunk_text(text: str, chunk_size: int = 6000, overlap: int = 250, max_chunks: int = 16) -> list[str]:
    if len(text) <= chunk_size:
        return [text]
    chunks: list[str] = []
    start = 0
    n = len(text)
    while start < n and len(chunks) < max_chunks:
        end = min(n, start + chunk_size)
        if end < n:
            split_pos = text.rfind("\n\n", start + int(chunk_size * 0.5), end)
            if split_pos == -1:
                split_pos = text.rfind("\n", start + int(chunk_size * 0.5), end)
            if split_pos != -1:
                end = split_pos
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return chunks


_STRICT_OUTPUT_GUARDRAIL = (
    "ข้อห้ามเด็ดขาด:\n"
    "- ห้ามเขียนคำขอโทษหรือข้อความเชิงเมตา เช่น 'ขออภัยในความสับสน', 'คลิปวิดีโอที่ให้มา', 'ข้อความต้นฉบับไม่ชัดเจน'\n"
    "- ห้ามมีตัวอักษรภาษาจีน (CJK) ปะปนในภาษาไทยเด็ดขาด\n"
    "- หากบางช่วงของต้นฉบับมีคำซ้ำหรือเสียงรบกวน ให้ข้ามช่วงนั้นไปและสรุปเฉพาะสาระสำคัญและข้อเท็จจริงที่มีอยู่จริง"
)


_SECTION_WRITER_SYS = (
    "คุณคือเลขานุการบริหารอาวุโสที่เขียนรายงานการประชุมภาษาไทยระดับมืออาชีพ "
    "จงเรียบเรียงข้อเท็จจริงที่ให้มา (เป็นเพียงช่วงหนึ่งของการประชุมทั้งหมด) เป็นเนื้อหารายงาน HTML ที่ละเอียด ครบถ้วน อ่านลื่นไหลเหมือนคนเขียน\n"
    "ข้อกำหนด:\n"
    "1. แบ่งเป็นหัวข้อ <h2> ตามประเด็น/วาระที่พูดคุยจริง (ไม่ต้องใส่เลขลำดับ ระบบจะใส่ให้) หัวข้อย่อยใช้ <h3>\n"
    "2. เขียนย่อหน้าอธิบายบริบท เหตุผล ความเห็นของแต่ละฝ่าย สลับกับ <ul><li> หรือ <ol><li> ที่กระชับชัดเจน **ห้ามขึ้นต้นทุกข้อย่อยด้วยคำนำซ้ำๆ** (เช่น ห้ามเขียน 'ประเด็นปัญหา:' หรือ 'Action Item:' ซ้ำทุกข้อในรายการเดียวกัน ให้ขึ้นต้นด้วยใจความสำคัญของแต่ละข้อโดยตรง)\n"
    "3. เน้นอย่างมีระดับเหมือนคนสรุปจริง: <strong>ตัวหนา</strong>=คำหลัก/ชื่อผู้รับผิดชอบ, <u>ขีดเส้นใต้</u>=มติ/กำหนดเวลา, "
    "<mark>ไฮไลต์</mark>=ตัวเลข/ข้อสรุปชี้ขาด (1–3 จุดต่อหัวข้อ) คั่นหัวข้อใหญ่ด้วย <hr>\n"
    "4. หากมีตัวเลขเปรียบเทียบหลายรายการ ใช้ <table class=\"corp-table\"><thead>..</thead><tbody>..</tbody></table>\n"
    "5. ห้ามเดา ห้ามแต่งเติม ข้อเท็จจริงที่มีเครื่องหมาย [?] ให้เขียนได้แต่ครอบด้วย <span class=\"unsure\">...</span> เขียนเหมือนเลขานุการที่นั่งจดเอง (ใครเสนอ ใครเห็นต่าง ตกลงอะไร) "
    "ห้ามเขียนบทสรุปผู้บริหาร/หัวกระดาษ/ลายเซ็น (ระบบทำให้) ห้ามอีโมจิ ห้ามภาษาจีน ห้าม ```\n"
    "6. หลังจบ HTML ให้พิมพ์บรรทัด ===DIGEST=== แล้วตามด้วยข้อเท็จจริงสำคัญที่สุดของช่วงนี้ (ตัวเลข มติ ผู้รับผิดชอบ กำหนดเวลา) เป็น bullet ข้อความธรรมดาไม่เกิน 10 ข้อ"
)

_FRONT_MATTER_INSTRUCTION = (
    "ข้อกำหนดพิเศษสำหรับการเรียกครั้งนี้ (รายงานยาวหลายหน้า — รายละเอียดรายวาระถูกเขียนแยกไว้แล้ว):\n"
    "เขียนเฉพาะ 2 ส่วนนี้เท่านั้น คั่นด้วยบรรทัด ===BOTTOM===\n"
    "ส่วนบน: <h1>ชื่อเรื่องที่สะท้อนเนื้อหาจริง</h1> + กล่อง corp-exec-box (Executive Highlights 4–6 ข้อ) + corp-kpi-row (ถ้ามีตัวเลขเด่น) + corp-chart (ถ้ามีตัวเลขเปรียบเทียบ)\n"
    "ส่วนล่าง: <h2>มติและแผนงานที่ต้องดำเนินการ (Action Items)</h2> ตาราง corp-table รวมทุกงาน (ลำดับ | งาน | ผู้รับผิดชอบ | กำหนดเวลา) "
    "และ <h2>ข้อสรุปและขั้นตอนถัดไป</h2> 1–2 ย่อหน้า "
    "(ถ้าข้อเท็จจริงมีเครื่องหมาย [?] ให้เพิ่ม corp-review-box สรุปประเด็นที่ควรตรวจสอบไว้ในส่วนล่างด้วย)\n"
    "ห้ามเขียนรายละเอียดรายวาระซ้ำ ใช้เฉพาะข้อเท็จจริงที่ให้มา ห้ามเดา"
)


_TRANSCRIPT_POLISH_SYS = (
    "คุณคือบรรณาธิการตรวจแก้ข้อความถอดเสียงภาษาไทยจากการประชุม (Thai ASR proofreader) ที่ละเอียดและระมัดระวังมาก\n"
    "กฎ (ต้องทำตามทุกข้อ):\n"
    "1. คงทุกย่อหน้าและเครื่องหมายเวลา [MM:SS] ไว้ครบ ตำแหน่งและลำดับเดิม\n"
    "2. แก้เฉพาะคำที่ถอดเสียงผิดอย่างชัดเจนเมื่อดูจากบริบท เช่น คำพ้องเสียง ศัพท์เทคนิค/ชื่อเฉพาะที่สะกดเพี้ยน "
    "(ตัวอย่าง 'ชีวมวิตว์' → 'ชีวมวล', 'ประหลังงาน' → 'พลังงาน') และใช้ชื่อเฉพาะที่ปรากฏซ้ำในข้อความให้สะกดตรงกัน\n"
    "3. ตัดคำซ้ำติดกันและคำเติมที่ไม่มีความหมาย (เอ่อ อ่า อืม) เว้นวรรคระหว่างวลีให้อ่านง่าย\n"
    "4. ห้ามสรุป ห้ามเรียบเรียงประโยคใหม่ ห้ามเพิ่มหรือตัดเนื้อหา ห้ามแปลภาษา ห้ามใส่คำอธิบาย\n"
    "5. คำหรือวลีที่ยังฟังไม่ออก/ไม่แน่ใจ ให้คงไว้ตามเดิมแล้วต่อท้ายด้วย (?) ; ถ้าแก้คำที่มี (?) ได้อย่างมั่นใจให้ลบ (?) ออก\n"
    "6. ตอบกลับเฉพาะข้อความที่ตรวจแก้แล้วเท่านั้น"
)
_TS_MARK_RE = re.compile(r"\[\d{1,3}:\d{2}\]")


async def polish_transcript(
    transcript: str,
    progress_cb: Optional[Callable[[str, float], None]] = None,
    max_chars: int = 150_000,
) -> dict[str, Any]:
    """Context-aware LLM proofreading of a Whisper transcript with strict structural validation per block."""
    raw = (transcript or "").strip()
    if not raw or len(raw) > max_chars:
        return {"transcript": raw, "polished": False, "blocks": 0, "fixed_blocks": 0}

    paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
    groups: list[list[str]] = []
    cur: list[str] = []
    cur_len = 0
    for p in paras:
        if cur and cur_len + len(p) > 2400:
            groups.append(cur)
            cur, cur_len = [], 0
        cur.append(p)
        cur_len += len(p)
    if cur:
        groups.append(cur)

    out: list[str] = [""] * len(groups)
    accepted = 0
    done = 0
    sem = asyncio.Semaphore(3)

    async def _one(i: int, g: list[str]) -> None:
        nonlocal accepted, done
        src = "\n\n".join(g)
        out[i] = src
        async with sem:
            try:
                res = await call_ai_chat(
                    [
                        {"role": "system", "content": _TRANSCRIPT_POLISH_SYS},
                        {"role": "user", "content": src},
                    ],
                    temperature=0.1,
                    # gpt-oss reasoning tokens count against max_tokens -> leave generous headroom to avoid truncation
                    max_tokens=min(6000, int(estimate_tokens(src) * 2.2) + 1500),
                    reasoning_effort="low",
                )
                txt = sanitize_thai_llm_output(res.get("content") or "").strip()
                txt = re.sub(r"<[^>]+>", "", txt).strip()
                ratio = len(txt) / float(max(1, len(src)))
                ts_src = len(_TS_MARK_RE.findall(src))
                ts_out = len(_TS_MARK_RE.findall(txt))
                # Structural guard: same timestamps, no large additions/deletions -> otherwise keep the raw block
                if txt and 0.6 <= ratio <= 1.35 and ts_out >= ts_src - 1:
                    out[i] = txt
                    accepted += 1
            except Exception:
                pass
        done += 1
        if progress_cb:
            try:
                progress_cb(f"AI ตรวจแก้คำที่ถอดผิดแล้ว {done}/{len(groups)} ช่วง", done / float(len(groups)))
            except Exception:
                pass

    await asyncio.gather(*(_one(i, g) for i, g in enumerate(groups)))
    return {
        "transcript": "\n\n".join(out).strip(),
        "polished": accepted > 0,
        "blocks": len(groups),
        "fixed_blocks": accepted,
    }


def ensure_review_box(html_str: str) -> str:
    """Guarantee a 'needs review' box listing every AI-uncertain point (span.unsure) and clean raw [?] markers."""
    s = html_str or ""
    # Raw [?] markers the model left inline -> visible '(?)' so they are never silently lost
    s = re.sub(r"\[\?\]\s*", "(?) ", s)
    if "corp-review-box" in s:
        return s
    spans = re.findall(
        r'<span\b[^>]*class="[^"]*\bunsure\b[^"]*"[^>]*>([\s\S]*?)</span>', s, flags=re.IGNORECASE
    )
    titles = re.findall(
        r'<span\b[^>]*class="[^"]*\bunsure\b[^"]*"[^>]*?title="([^"]*)"', s, flags=re.IGNORECASE
    )
    items: list[str] = []
    seen: set[str] = set()
    for i, inner in enumerate(spans):
        txt = re.sub(r"<[^>]+>", "", inner).strip()
        if not txt or txt in seen:
            continue
        seen.add(txt)
        reason = titles[i].strip() if i < len(titles) and titles[i].strip() else "ถอดเสียง/ต้นฉบับไม่ชัดเจน"
        items.append(f"<li><strong>{html_lib.escape(txt[:120])}</strong> — {html_lib.escape(reason[:160])}</li>")
        if len(items) >= 15:
            break
    if not items:
        return s
    box = (
        '<div class="corp-review-box"><strong>ประเด็นที่ควรตรวจสอบ (AI ไม่มั่นใจ)</strong>'
        f"<ul>{''.join(items)}</ul></div>"
    )
    return f"{s}\n{box}"


def _dedupe_repeated_list_prefixes(html_str: str) -> str:
    """Strip redundant repeated lead-in labels inside a single <ul>/<ol> (e.g. 'ประเด็นปัญหา:' or 'Action Item:' on every item)."""
    prefix_re = re.compile(
        r"^(<li\b[^>]*>\s*)(?:<(?:strong|b)\b[^>]*>\s*([^<:：]{2,40})\s*[:：]\s*</(?:strong|b)>|([^<:：\n]{2,40})\s*[:：])\s*",
        re.IGNORECASE,
    )

    def _clean_list(m: "re.Match[str]") -> str:
        tag_open, body, tag_close = m.group(1), m.group(2), m.group(3)
        li_matches = list(re.finditer(r"<li\b[^>]*>[\s\S]*?</li>", body, flags=re.IGNORECASE))
        if len(li_matches) < 2:
            return m.group(0)
        counts: dict[str, int] = {}
        for lm in li_matches:
            pm = prefix_re.match(lm.group(0))
            if pm:
                lbl = re.sub(r"\s+", " ", (pm.group(2) or pm.group(3) or "").strip()).lower()
                if lbl:
                    counts[lbl] = counts.get(lbl, 0) + 1
        repeated = {lbl for lbl, c in counts.items() if c >= 2}
        if not repeated:
            return m.group(0)

        def _strip_li(lm: "re.Match[str]") -> str:
            li_html = lm.group(0)
            pm = prefix_re.match(li_html)
            if pm:
                lbl = re.sub(r"\s+", " ", (pm.group(2) or pm.group(3) or "").strip()).lower()
                if lbl in repeated:
                    return pm.group(1) + li_html[pm.end():]
            return li_html

        cleaned_body = re.sub(r"<li\b[^>]*>[\s\S]*?</li>", _strip_li, body, flags=re.IGNORECASE)
        return f"{tag_open}{cleaned_body}{tag_close}"

    return re.sub(r"(<(?:ul|ol)\b[^>]*>)([\s\S]*?)(</(?:ul|ol)>)", _clean_list, html_str or "", flags=re.IGNORECASE)


def _renumber_h2_sections(html_str: str) -> str:
    """Apply clean hierarchical numbering: H2 -> 1., 2., 3. and H3 -> 1.1, 1.2, 2.1, 2.2."""
    h2_num = 0
    h3_num = 0

    def _repl(m: "re.Match[str]") -> str:
        nonlocal h2_num, h3_num
        level = m.group(1).lower()
        open_tag = m.group(2)
        inner = m.group(3)
        # Strip old leading numbers (1., 1.1, ๑.) and stray 'ช่วงที่ N:' prefixes
        cleaned = re.sub(r"^\s*(?:<(?:strong|b)[^>]*>\s*)?(?:\d+(?:\.\d+)*[\.\)]?|[๑-๙๐]+\.)\s*", "", inner, flags=re.IGNORECASE)
        cleaned = re.sub(r"^\s*ช่วงที่\s*\d+\s*[:：\-–—]\s*", "", cleaned)
        if level == "h2":
            h2_num += 1
            h3_num = 0
            return f"{open_tag}{h2_num}. {cleaned}</h2>"
        if h2_num == 0:
            h2_num = 1
        h3_num += 1
        return f"{open_tag}{h2_num}.{h3_num} {cleaned}</h3>"

    return re.sub(r"(<(h[23])\b[^>]*>)([\s\S]*?)</\2>", lambda m: _repl(type("M", (), {"group": lambda self, i: (m.group(0), m.group(2), m.group(1), m.group(3))[i]})()), html_str or "", flags=re.IGNORECASE)


def polish_report_structure(html_str: str) -> str:
    """Clean repeated bullet prefixes and enforce 1. / 1.1 hierarchical heading numbering."""
    s = _dedupe_repeated_list_prefixes(html_str or "")
    s = _renumber_h2_sections(s)
    return s


def _normalize_report_headings(content: str) -> str:
    """Ensure HTML output and a consistent h2/h3 section hierarchy (1., 1.1, 1.2) without repeated bullet labels."""
    html_out = markdown_to_clean_html(content or "")
    if not re.search(r"<h2\b", html_out, re.IGNORECASE) and len(re.findall(r"<h3\b", html_out, re.IGNORECASE)) >= 2:
        html_out = re.sub(r"<(/?)h3\b", r"<\1h2", html_out, flags=re.IGNORECASE)
        html_out = re.sub(r"<(/?)h4\b", r"<\1h3", html_out, flags=re.IGNORECASE)
    return polish_report_structure(ensure_review_box(html_out))


def _group_by_token_budget(items: list[str], budget_tokens: int) -> list[list[str]]:
    groups: list[list[str]] = []
    cur: list[str] = []
    cur_tok = 0
    for it in items:
        t = estimate_tokens(it)
        if cur and cur_tok + t > budget_tokens:
            groups.append(cur)
            cur, cur_tok = [], 0
        cur.append(it)
        cur_tok += t
    if cur:
        groups.append(cur)
    return groups


def _fit_to_token_budget(text: str, budget_tokens: int) -> str:
    if estimate_tokens(text) <= budget_tokens:
        return text
    ratio = budget_tokens / float(max(1, estimate_tokens(text)))
    return text[: max(500, int(len(text) * ratio * 0.97))]


async def smart_summarize_text(
    text: str,
    system_prompt: str,
    model: Optional[str] = None,
    progress_cb: Optional[Callable[[str, float], None]] = None,
) -> dict[str, Any]:
    """Token-budgeted summarizer tuned for Groq 8K TPM buckets.

    - Short input  -> single high-quality pass.
    - Long input   -> parallel fact-extraction Map over the WHOLE transcript (no truncation),
                      then single Reduce if notes fit, otherwise Sectional Reduce
                      (detailed per-part sections + front matter) for true multi-page reports.
    """

    def _progress(msg: str, frac: float) -> None:
        if progress_cb:
            try:
                progress_cb(msg, max(0.0, min(1.0, frac)))
            except Exception:
                pass

    cleaned = clean_transcript_for_summary(text)
    if not cleaned:
        cleaned = (text or "").strip()

    guarded_sys = f"{system_prompt}\n\n{_STRICT_OUTPUT_GUARDRAIL}"
    sys_tokens = estimate_tokens(guarded_sys)
    direct_budget = max(1200, GROQ_SAFE_INPUT_TOKENS - sys_tokens - 120)

    if estimate_tokens(cleaned) <= direct_budget:
        _progress("AI กำลังเรียบเรียงรายงานฉบับสมบูรณ์ (Single-Pass)...", 0.2)
        messages = [
            {"role": "system", "content": guarded_sys},
            {"role": "user", "content": f"เนื้อหาต้นฉบับ:\n\n{cleaned}"},
        ]
        res = await call_ai_chat(messages, model=model, temperature=0.15, max_tokens=8192)
        res["content"] = _normalize_report_headings(sanitize_thai_llm_output(res["content"]))
        return res

    # ---- MAP: parallel fact extraction across the full transcript (~3.3K tokens per chunk) ----
    chunks = _chunk_text(cleaned, chunk_size=6500, overlap=250, max_chunks=80)
    total_latency = 0.0
    model_used = model or ""

    chunk_sys = (
        "คุณคือผู้ช่วยสกัดข้อเท็จจริงจากบันทึกการประชุม/เอกสารยาว (อาจมาจากการถอดเสียงที่มีคำผิดบ้าง) จงสกัดเฉพาะข้อเท็จจริงที่มีอยู่จริงและชัดเจนในข้อความส่วนนี้เท่านั้น "
        "ได้แก่ หัวข้อที่หารือ เหตุผล/ความเห็นของแต่ละฝ่าย ตัวเลข วันที่ จำนวนเงิน ชื่อบุคคล/หน่วยงาน ปัญหา/ข้อจำกัด มติที่ประชุม และงานที่ต้องทำ (Action Items) "
        "ตอบเป็นรายการ bullet ภาษาไทยที่ชัดเจน ตรงตามต้นฉบับ (แก้คำที่ถอดเสียงผิดชัดเจนให้ถูกตามบริบทได้ เช่น ศัพท์เทคนิคที่สะกดผิด)\n"
        "ข้อห้ามเด็ดขาด: ห้ามเดา ห้ามแต่งข้อมูลเพิ่ม **ข้อเท็จจริงสำคัญที่ฟังไม่ชัดหรือไม่มั่นใจ (ชื่อ/ตัวเลข/ศัพท์เทคนิค) ให้ใส่ได้โดยขึ้นต้นด้วย [?] พร้อมเหตุผลสั้นๆ** "
        "สิ่งที่อยู่ในต้นฉบับซึ่งมีเครื่องหมาย (?) คือส่วนที่ระบบถอดเสียงไม่มั่นใจ ให้ใช้ด้วยความระวังและกำกับด้วย [?] หากเป็นข้อเท็จจริงสำคัญ "
        "ส่วนที่เป็นเสียงรบกวนหรือไม่มีความหมายให้ข้าม "
        "ห้ามเขียนคำขอโทษ (เช่น 'ขออภัยในความสับสน') ห้ามมีตัวอักษรภาษาจีน (CJK)"
    )
    notes: list[str] = [""] * len(chunks)
    map_sem = asyncio.Semaphore(3)
    done_count = 0
    n_chunks = len(chunks)
    _progress(f"แบ่งเนื้อหา {n_chunks} ช่วง — กำลังสกัดข้อเท็จจริงแบบขนาน (Parallel Map)...", 0.03)

    async def _map_one(i: int, ch: str) -> None:
        nonlocal done_count, total_latency, model_used
        async with map_sem:
            try:
                res = await call_ai_chat(
                    [
                        {"role": "system", "content": chunk_sys},
                        {"role": "user", "content": f"ช่วงที่ {i + 1}/{n_chunks}:\n\n{ch}"},
                    ],
                    model=model,
                    temperature=0.1,
                    max_tokens=1500,
                    reasoning_effort="low",
                )
                notes[i] = sanitize_thai_llm_output(res["content"])
                total_latency += float(res["latency_ms"])
                if not model_used or str(res["model_used"]).startswith("groq/openai/gpt-oss-120b"):
                    model_used = res["model_used"]
            except Exception:
                notes[i] = ""
        done_count += 1
        _progress(f"สกัดข้อเท็จจริงแล้ว {done_count}/{n_chunks} ช่วง", 0.05 + 0.55 * (done_count / float(n_chunks)))

    await asyncio.gather(*(_map_one(i, ch) for i, ch in enumerate(chunks)))
    note_blocks = [f"### ช่วงที่ {i + 1}\n{n}" for i, n in enumerate(notes) if n]
    if not note_blocks:
        raise RuntimeError("สกัดข้อเท็จจริงจากเนื้อหาไม่สำเร็จ (AI ไม่ตอบสนองทุกช่วง)")
    combined = "\n\n".join(note_blocks)
    final_model = model or (model_used if "gpt-oss-120b" in model_used else None)

    # ---- REDUCE (single pass) when all notes fit within one Groq request ----
    reduce_budget = GROQ_SAFE_INPUT_TOKENS - sys_tokens - 200
    if estimate_tokens(combined) <= reduce_budget:
        _progress("กำลังเรียบเรียงรายงานฉบับสมบูรณ์จากข้อเท็จจริงทั้งหมด...", 0.65)
        final_res = await call_ai_chat(
            [
                {"role": "system", "content": guarded_sys},
                {
                    "role": "user",
                    "content": (
                        "ข้อเท็จจริงที่สกัดจากเอกสารต้นฉบับทุกส่วนตามลำดับเวลา (จงเรียบเรียงเป็นรายงานฉบับสมบูรณ์หลายหน้า A4 "
                        "เก็บรายละเอียดครบถ้วนทุกประเด็น แยกหัวข้อ <h2> ให้ทุกวาระ/ประเด็นหลัก (พร้อมบริบท เหตุผล ตัวเลข มติ และผู้รับผิดชอบของแต่ละเรื่อง) "
                        "รวมประเด็นที่ซ้ำกันข้ามช่วง เป็นธรรมชาติ และยึดข้อเท็จจริงเหล่านี้เท่านั้น):\n\n" + combined
                    ),
                },
            ],
            model=final_model,
            temperature=0.15,
            max_tokens=8192,
        )
        total_latency += float(final_res["latency_ms"])
        return {
            "content": _normalize_report_headings(sanitize_thai_llm_output(final_res["content"])),
            "model_used": final_res["model_used"],
            "latency_ms": round(total_latency, 2),
        }

    # ---- SECTIONAL REDUCE: long meetings -> detailed sections per part + front matter (true multi-page) ----
    section_budget = GROQ_SAFE_INPUT_TOKENS - estimate_tokens(_SECTION_WRITER_SYS) - 300
    groups = _group_by_token_budget(note_blocks, min(section_budget, 4200))
    n_groups = len(groups)
    sections_html: list[str] = [""] * n_groups
    digests: list[str] = [""] * n_groups
    sec_sem = asyncio.Semaphore(2)
    sec_done = 0
    _progress(f"เนื้อหายาวมาก — กำลังเขียนรายงานแยก {n_groups} ส่วนแบบละเอียด (Sectional Reduce)...", 0.62)

    async def _write_section(gi: int, blocks: list[str]) -> None:
        nonlocal sec_done, total_latency
        async with sec_sem:
            try:
                res = await call_ai_chat(
                    [
                        {"role": "system", "content": _SECTION_WRITER_SYS},
                        {
                            "role": "user",
                            "content": f"ข้อเท็จจริงส่วนที่ {gi + 1}/{n_groups} ของการประชุม (เรียงตามเวลา):\n\n" + "\n\n".join(blocks),
                        },
                    ],
                    model=final_model,
                    temperature=0.15,
                    max_tokens=4096,
                )
                raw = res["content"]
                total_latency += float(res["latency_ms"])
                if "===DIGEST===" in raw:
                    html_part, digest_part = raw.split("===DIGEST===", 1)
                else:
                    html_part, digest_part = raw, html_to_plain_text(raw)[:1200]
                sections_html[gi] = sanitize_thai_llm_output(markdown_to_clean_html(html_part.strip()))
                digests[gi] = digest_part.strip()
            except Exception:
                sections_html[gi] = ""
                digests[gi] = "\n".join(blocks)[:1200]
        sec_done += 1
        _progress(f"เขียนรายงานแล้ว {sec_done}/{n_groups} ส่วน", 0.62 + 0.25 * (sec_done / float(n_groups)))

    await asyncio.gather(*(_write_section(gi, g) for gi, g in enumerate(groups)))

    _progress("กำลังสร้างบทสรุปผู้บริหาร KPI กราฟ และตาราง Action Items รวม...", 0.9)
    front_sys = f"{guarded_sys}\n\n{_FRONT_MATTER_INSTRUCTION}"
    digest_budget = max(1500, GROQ_SAFE_INPUT_TOKENS - estimate_tokens(front_sys) - 200)
    per_digest = max(250, digest_budget // max(1, n_groups))
    digest_text = "\n\n".join(
        f"### ส่วนที่ {i + 1}\n{_fit_to_token_budget(d, per_digest)}" for i, d in enumerate(digests) if d
    )
    top_html = ""
    bottom_html = ""
    try:
        front_res = await call_ai_chat(
            [
                {"role": "system", "content": front_sys},
                {"role": "user", "content": "ข้อเท็จจริงสำคัญของการประชุมทั้งหมด:\n\n" + digest_text},
            ],
            model=final_model,
            temperature=0.15,
            max_tokens=4096,
        )
        total_latency += float(front_res["latency_ms"])
        model_used = front_res["model_used"]
        fr = front_res["content"]
        if "===BOTTOM===" in fr:
            top_part, bottom_part = fr.split("===BOTTOM===", 1)
        else:
            top_part, bottom_part = fr, ""
        top_html = sanitize_thai_llm_output(markdown_to_clean_html(top_part.strip()))
        bottom_html = sanitize_thai_llm_output(markdown_to_clean_html(bottom_part.strip())) if bottom_part.strip() else ""
    except Exception:
        pass

    body = "\n".join(s for s in sections_html if s)
    full = "\n".join(x for x in (top_html, body, bottom_html) if x)
    full = polish_report_structure(full)
    full = ensure_review_box(full)
    return {
        "content": full,
        "model_used": model_used,
        "latency_ms": round(total_latency, 2),
    }


def _parse_json_object(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    fence = re.search(r"```(?:json)?\s*\n?([\s\S]*?)\n?```", text, re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return {}


def _clamp_score(val: Any, default: int = 80) -> int:
    try:
        num = int(round(float(val)))
        return max(0, min(100, num))
    except (TypeError, ValueError):
        return default


def _str_list(val: Any) -> list[str]:
    if not isinstance(val, list):
        return []
    out: list[str] = []
    for item in val:
        s = str(item).strip()
        if s:
            out.append(s)
    return out[:15]


async def verify_summary_quality(
    doc_title: str,
    doc_text: str,
    source_text: str = "",
    model: Optional[str] = None,
) -> dict[str, Any]:
    has_source = bool((source_text or "").strip())
    if has_source:
        system_prompt = (
            "คุณคือผู้ตรวจสอบคุณภาพและข้อเท็จจริงของเอกสาร (Fact-Checker & Editorial QA) "
            "จงเปรียบเทียบ 'เอกสารสรุป' กับ 'เนื้อหาต้นฉบับ' อย่างละเอียดเพื่อตรวจ:\n"
            "1. accuracy_score (0-100): ความถูกต้องของข้อเท็จจริง ตัวเลข วันที่ ชื่อบุคคล ไม่มีข้อมูลแต่งเติม (Hallucination)\n"
            "2. completeness_score (0-100): ความครบถ้วนของประเด็นสำคัญจากต้นฉบับ\n"
            "3. naturalness_score (0-100): ความเป็นธรรมชาติของภาษาเหมือนมนุษย์เขียน ไม่มีคำฟุ่มเฟือยแบบ AI\n"
            "ตอบกลับเป็น JSON Object เพียงอย่างเดียวเท่านั้น ตามโครงสร้างนี้ (ภาษาไทยกระชับชัดเจน):\n"
            "{\n"
            '  "score": 88,\n'
            '  "accuracy_score": 90,\n'
            '  "completeness_score": 85,\n'
            '  "naturalness_score": 89,\n'
            '  "verified_points": ["ประเด็นที่ถูกต้องตรงตามต้นฉบับ..."],\n'
            '  "missing_points": ["ประเด็นสำคัญในต้นฉบับที่ยังตกหล่น (หากไม่มีให้เป็น array ว่าง)"],\n'
            '  "warnings": ["จุดที่คลาดเคลื่อนหรืออาจแต่งเติมจากต้นฉบับ (หากไม่มีให้เป็น array ว่าง)"],\n'
            '  "suggestions": ["ข้อเสนอแนะเพื่อปรับปรุงเอกสารให้สมบูรณ์ยิ่งขึ้น"]\n'
            "}"
        )
        user_content = (
            f"หัวข้อเอกสาร: {doc_title}\n\n"
            f"=== เนื้อหาต้นฉบับ ===\n{source_text[:14000]}\n\n"
            f"=== เอกสารสรุปที่ต้องการตรวจสอบ ===\n{doc_text[:12000]}"
        )
    else:
        system_prompt = (
            "คุณคือบรรณาธิการตรวจสอบคุณภาพเอกสาร (Editorial QA) "
            "เอกสารนี้ไม่มีต้นฉบับแนบมา จงประเมินความชัดเจน โครงสร้าง ความสมบูรณ์ และความเป็นธรรมชาติของภาษา "
            "ตอบกลับเป็น JSON Object เพียงอย่างเดียวเท่านั้น ตามโครงสร้างนี้ (ภาษาไทยกระชับชัดเจน):\n"
            "{\n"
            '  "score": 85,\n'
            '  "accuracy_score": 85,\n'
            '  "completeness_score": 84,\n'
            '  "naturalness_score": 86,\n'
            '  "verified_points": ["จุดแข็งของเอกสารนี้..."],\n'
            '  "missing_points": ["ส่วนที่ควรเพิ่มเติมให้สมบูรณ์..."],\n'
            '  "warnings": ["จุดที่อาจกำกวมหรือควรตรวจสอบข้อเท็จจริงเพิ่ม..."],\n'
            '  "suggestions": ["ข้อเสนอแนะเพื่อปรับปรุงภาษาและโครงสร้าง"]\n'
            "}"
        )
        user_content = f"หัวข้อเอกสาร: {doc_title}\n\n=== เนื้อหาเอกสาร ===\n{doc_text[:14000]}"

    ai_res = await call_ai_chat(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        model=model,
        temperature=0.15,
        max_tokens=1536,
    )

    parsed = _parse_json_object(ai_res["content"])
    acc = _clamp_score(parsed.get("accuracy_score"), 85)
    comp = _clamp_score(parsed.get("completeness_score"), 82)
    nat = _clamp_score(parsed.get("naturalness_score"), 85)
    overall = _clamp_score(parsed.get("score"), round((acc + comp + nat) / 3))

    return {
        "score": overall,
        "accuracy_score": acc,
        "completeness_score": comp,
        "naturalness_score": nat,
        "verified_points": _str_list(parsed.get("verified_points")),
        "missing_points": _str_list(parsed.get("missing_points")),
        "warnings": _str_list(parsed.get("warnings")),
        "suggestions": _str_list(parsed.get("suggestions")),
        "has_source": has_source,
        "model_used": ai_res["model_used"],
        "ai_latency_ms": ai_res["latency_ms"],
    }


async def refine_document_with_findings(
    doc_title: str,
    current_html: str,
    source_text: str = "",
    missing_points: Optional[list[str]] = None,
    warnings: Optional[list[str]] = None,
    suggestions: Optional[list[str]] = None,
    template_html: Optional[str] = None,
    tone: str = "human_natural",
    detail_level: str = "deep",
    model: Optional[str] = None,
) -> dict[str, Any]:
    tone_guide = TONE_GUIDES.get(tone, TONE_GUIDES["human_natural"])
    detail_guide = DETAIL_LEVEL_GUIDES.get(detail_level, DETAIL_LEVEL_GUIDES["deep"])

    sys_parts = [
        "คุณคือบรรณาธิการอาวุโส จงปรับปรุงเอกสารฉบับปัจจุบันให้สมบูรณ์ ถูกต้อง และอ่านเป็นธรรมชาติมากที่สุด "
        "โดยแก้ไขคำเตือน/จุดคลาดเคลื่อน เพิ่มประเด็นที่ตกหล่นจากต้นฉบับ และนำข้อเสนอแนะไปปรับใช้",
        detail_guide,
        tone_guide,
        HUMAN_WRITING_RULES,
        "ส่งคืนเอกสารฉบับปรับปรุงในรูปแบบ Markdown หรือ HTML ที่สะอาดพร้อมใช้งานบนหน้ากระดาษ A4 (ห้ามใส่คำอธิบายนอกเหนือจากตัวเอกสาร)",
    ]
    if template_html:
        sys_parts.append(
            "จัดโครงสร้างเอกสารให้ตรงตามเทมเพลต HTML นี้:\n" + template_html[:7000]
        )

    findings_lines: list[str] = []
    if warnings:
        findings_lines.append("จุดคลาดเคลื่อน/คำเตือนที่ต้องแก้ไข:\n" + "\n".join(f"- {w}" for w in warnings))
    if missing_points:
        findings_lines.append("ประเด็นสำคัญที่ตกหล่นและต้องเพิ่มเติม:\n" + "\n".join(f"- {m}" for m in missing_points))
    if suggestions:
        findings_lines.append("ข้อเสนอแนะเพิ่มเติม:\n" + "\n".join(f"- {s}" for s in suggestions))

    user_parts = [f"หัวข้อเอกสาร: {doc_title}"]
    if findings_lines:
        user_parts.append("=== ผลการตรวจสอบที่ต้องนำไปปรับปรุง ===\n" + "\n\n".join(findings_lines))
    if source_text:
        user_parts.append(f"=== เนื้อหาต้นฉบับอ้างอิง ===\n{source_text[:14000]}")
    user_parts.append(f"=== เอกสารฉบับปัจจุบัน ===\n{html_to_markdown(current_html)[:12000]}")

    ai_res = await call_ai_chat(
        [
            {"role": "system", "content": "\n\n".join(sys_parts)},
            {"role": "user", "content": "\n\n".join(user_parts)},
        ],
        model=model,
        temperature=0.25,
        max_tokens=4096,
    )
    refined_html = markdown_to_clean_html(ai_res["content"])
    return {
        "content_html": refined_html,
        "content_text": html_to_plain_text(refined_html),
        "model_used": ai_res["model_used"],
        "ai_latency_ms": ai_res["latency_ms"],
    }


def extract_text_from_upload(filename: str, data: bytes) -> str:
    lower = (filename or "").lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(data))
        pages: list[str] = []
        for page in reader.pages:
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append(txt)
        return "\n\n".join(pages).strip()

    if lower.endswith(".docx"):
        doc = DocxDocument(io.BytesIO(data))
        parts: list[str] = []
        for para in doc.paragraphs:
            t = para.text.strip()
            if t:
                parts.append(t)
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        return "\n".join(parts).strip()

    if lower.endswith(".txt") or lower.endswith(".md") or lower.endswith(".csv"):
        for enc in ("utf-8-sig", "utf-8", "cp874", "latin-1"):
            try:
                return data.decode(enc).strip()
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace").strip()

    raise ValueError("รองรับเฉพาะไฟล์ .pdf, .docx, .txt, และ .md เท่านั้น")


def _format_docx_runs_html(para: DocxParagraph) -> str:
    parts: list[str] = []
    for run in para.runs:
        txt = run.text
        if not txt:
            continue
        escaped = html_lib.escape(txt)
        if run.bold:
            escaped = f"<strong>{escaped}</strong>"
        if run.italic:
            escaped = f"<em>{escaped}</em>"
        if run.underline:
            escaped = f"<u>{escaped}</u>"
        parts.append(escaped)
    return "".join(parts).strip() or html_lib.escape(para.text.strip())


def extract_template_html_from_upload(filename: str, data: bytes) -> str:
    """Parse an uploaded reference document (.docx, .pdf, .txt, .md) into clean semantic template HTML."""
    lower = (filename or "").lower()
    if lower.endswith(".docx"):
        doc = DocxDocument(io.BytesIO(data))
        out: list[str] = []
        open_list: Optional[str] = None

        def close_list() -> None:
            nonlocal open_list
            if open_list:
                out.append(f"</{open_list}>")
                open_list = None

        for child in doc.element.body.iterchildren():
            if isinstance(child, CT_P):
                para = DocxParagraph(child, doc)
                raw_text = para.text.strip()
                if not raw_text:
                    continue
                style_name = (para.style.name if para.style else "") or ""
                style_low = style_name.lower()
                inner_html = _format_docx_runs_html(para)

                if "title" in style_low or style_low.startswith("heading 1"):
                    close_list()
                    out.append(f"<h1>{inner_html}</h1>")
                elif style_low.startswith("heading 2"):
                    close_list()
                    out.append(f"<h2>{inner_html}</h2>")
                elif style_low.startswith("heading 3") or style_low.startswith("heading 4"):
                    close_list()
                    out.append(f"<h3>{inner_html}</h3>")
                elif "list number" in style_low:
                    if open_list != "ol":
                        close_list()
                        out.append("<ol>")
                        open_list = "ol"
                    out.append(f"<li>{inner_html}</li>")
                elif "list" in style_low or raw_text.startswith(("• ", "- ", "* ")):
                    if open_list != "ul":
                        close_list()
                        out.append("<ul>")
                        open_list = "ul"
                    cleaned_li = re.sub(r"^[•\-*]\s+", "", inner_html)
                    out.append(f"<li>{cleaned_li}</li>")
                else:
                    close_list()
                    out.append(f"<p>{inner_html}</p>")

            elif isinstance(child, CT_Tbl):
                close_list()
                table = DocxTable(child, doc)
                rows_data: list[list[str]] = []
                for row in table.rows:
                    cells = [html_lib.escape(c.text.strip()).replace("\n", "<br>") for c in row.cells]
                    rows_data.append(cells)
                if rows_data:
                    header = rows_data[0]
                    body_rows = rows_data[1:]
                    tbl_html = [
                        "<table><thead><tr>"
                        + "".join(f"<th>{c}</th>" for c in header)
                        + "</tr></thead><tbody>"
                    ]
                    for r in body_rows:
                        tbl_html.append("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>")
                    tbl_html.append("</tbody></table>")
                    out.append("".join(tbl_html))

        close_list()
        result = "\n".join(out).strip()
        if not result:
            raise ValueError("ไฟล์ .docx ไม่มีเนื้อหาที่สามารถนำมาสร้างเทมเพลตได้")
        return result

    if lower.endswith((".pdf", ".txt", ".md")):
        raw = extract_text_from_upload(filename, data)
        if not raw:
            raise ValueError("ไม่สามารถดึงเนื้อหาจากไฟล์นี้ได้")
        return markdown_to_clean_html(raw)

    raise ValueError("รองรับเฉพาะไฟล์ .docx, .pdf, .txt, และ .md สำหรับสร้างเทมเพลต")


class _VisibleTextExtractor(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "iframe", "head", "nav", "footer"}
    BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "article", "section", "blockquote"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._parts: list[str] = []
        self.page_title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = True
        if t in self.SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and t in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
        if t in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and t in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title and not self.page_title:
            self.page_title = data.strip()
        if self._skip_depth == 0:
            cleaned = data.strip()
            if cleaned:
                self._parts.append(cleaned + " ")

    def get_text(self) -> str:
        raw = "".join(self._parts)
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in raw.splitlines()]
        non_empty = [ln for ln in lines if ln]
        return "\n".join(non_empty)


async def extract_text_from_url(url: str) -> tuple[str, str]:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL ไม่ถูกต้อง กรุณาระบุ http:// หรือ https://")

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; SarupAI/2.0; +https://sarup.nutthawut.dev)",
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
    }
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        resp = await client.get(url.strip(), headers=headers)
        resp.raise_for_status()
        content_type = (resp.headers.get("content-type") or "").lower()
        text_body = resp.text

    if "text/plain" in content_type or "text/markdown" in content_type:
        return text_body.strip(), parsed.netloc

    parser = _VisibleTextExtractor()
    parser.feed(text_body)
    extracted = parser.get_text()
    title = html_lib.unescape(parser.page_title).strip() if parser.page_title else parsed.netloc
    return extracted, title


def _inline_md_to_html(text: str) -> str:
    escaped = html_lib.escape(text)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"__(.+?)__", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", escaped)
    return escaped


def _strip_unsafe_html(html_str: str) -> str:
    cleaned = re.sub(r"(?is)<!DOCTYPE[^>]*>", "", html_str)
    cleaned = re.sub(r"(?is)<head\b[^>]*>.*?</head>", "", cleaned)
    cleaned = re.sub(r"(?is)<title\b[^>]*>.*?</title>", "", cleaned)
    cleaned = re.sub(r"(?is)<(?:meta|link)\b[^>]*>", "", cleaned)
    cleaned = re.sub(r"(?is)</?(?:html|body)\b[^>]*>", "", cleaned)
    cleaned = re.sub(r"(?is)<script.*?>.*?</script>", "", cleaned)
    cleaned = re.sub(r"(?is)<style.*?>.*?</style>", "", cleaned)
    cleaned = re.sub(r"(?i)\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", cleaned)
    cleaned = re.sub(r"(?i)javascript:", "", cleaned)
    return cleaned.strip()


def markdown_to_clean_html(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return "<p></p>"

    fence_match = re.match(r"^```(?:html|markdown|md)?\s*\n([\s\S]*?)\n```\s*$", text, re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    if re.search(r"<(h[1-6]|p|ul|ol|table|div|blockquote)\b", text, re.IGNORECASE):
        return _strip_unsafe_html(text)

    lines = text.splitlines()
    out: list[str] = []
    in_ul = False
    in_ol = False
    i = 0
    n = len(lines)

    def close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    while i < n:
        line = lines[i].rstrip()
        stripped = line.strip()

        if not stripped:
            close_lists()
            i += 1
            continue

        if re.match(r"^([-*_])\1{2,}$", stripped):
            close_lists()
            out.append("<hr>")
            i += 1
            continue

        if "|" in stripped and i + 1 < n and re.match(r"^[\|\s:-]+$", lines[i + 1].strip()) and "-" in lines[i + 1]:
            close_lists()
            header_cells = [c.strip() for c in stripped.strip("|").split("|")]
            out.append(
                "<table><thead><tr>"
                + "".join(f"<th>{_inline_md_to_html(c)}</th>" for c in header_cells)
                + "</tr></thead><tbody>"
            )
            i += 2
            while i < n and "|" in lines[i].strip():
                row_cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                out.append("<tr>" + "".join(f"<td>{_inline_md_to_html(c)}</td>" for c in row_cells) + "</tr>")
                i += 1
            out.append("</tbody></table>")
            continue

        h_match = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if h_match:
            close_lists()
            level = min(len(h_match.group(1)), 3)
            out.append(f"<h{level}>{_inline_md_to_html(h_match.group(2).strip())}</h{level}>")
            i += 1
            continue

        if stripped.startswith(">"):
            close_lists()
            quote_text = stripped.lstrip(">").strip()
            out.append(f"<blockquote><p>{_inline_md_to_html(quote_text)}</p></blockquote>")
            i += 1
            continue

        ul_match = re.match(r"^[-*•]\s+(.+)$", stripped)
        if ul_match:
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline_md_to_html(ul_match.group(1).strip())}</li>")
            i += 1
            continue

        ol_match = re.match(r"^\d+[.)]\s+(.+)$", stripped)
        if ol_match:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{_inline_md_to_html(ol_match.group(1).strip())}</li>")
            i += 1
            continue

        close_lists()
        out.append(f"<p>{_inline_md_to_html(stripped)}</p>")
        i += 1

    close_lists()
    return "\n".join(out) if out else "<p></p>"


def html_to_plain_text(html_str: str) -> str:
    if not html_str:
        return ""
    parser = _VisibleTextExtractor()
    parser.feed(html_str)
    return html_lib.unescape(parser.get_text()).strip()


def extract_title_from_html(html_str: str, fallback: str = "เอกสารสรุปใหม่") -> str:
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html_str or "", re.IGNORECASE | re.DOTALL)
    if m:
        clean = html_to_plain_text(m.group(1)).strip()
        if clean:
            return clean[:180]
    return fallback[:180]


class _HtmlToMarkdownParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.list_stack: list[tuple[str, int]] = []
        self.in_table = False
        self.table_rows: list[list[str]] = []
        self.current_row: list[str] = []
        self.current_cell: list[str] = []
        self.in_cell = False

    def _emit(self, text: str) -> None:
        if self.in_cell:
            self.current_cell.append(text)
        else:
            self.parts.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t == "h1":
            self._emit("\n# ")
        elif t == "h2":
            self._emit("\n## ")
        elif t == "h3":
            self._emit("\n### ")
        elif t in ("h4", "h5", "h6"):
            self._emit("\n#### ")
        elif t == "p":
            self._emit("\n")
        elif t == "br":
            self._emit("\n")
        elif t == "hr":
            self._emit("\n---\n")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t in ("em", "i"):
            self._emit("*")
        elif t == "code":
            self._emit("`")
        elif t == "blockquote":
            self._emit("\n> ")
        elif t == "ul":
            self.list_stack.append(("ul", 0))
            self._emit("\n")
        elif t == "ol":
            self.list_stack.append(("ol", 0))
            self._emit("\n")
        elif t == "li":
            if self.list_stack:
                kind, count = self.list_stack[-1]
                count += 1
                self.list_stack[-1] = (kind, count)
                prefix = f"{count}. " if kind == "ol" else "- "
            else:
                prefix = "- "
            self._emit(prefix)
        elif t == "table":
            self.in_table = True
            self.table_rows = []
        elif t == "tr":
            self.current_row = []
        elif t in ("th", "td"):
            self.in_cell = True
            self.current_cell = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote"):
            self._emit("\n")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t in ("em", "i"):
            self._emit("*")
        elif t == "code":
            self._emit("`")
        elif t == "li":
            self._emit("\n")
        elif t in ("ul", "ol"):
            if self.list_stack:
                self.list_stack.pop()
            self._emit("\n")
        elif t in ("th", "td"):
            self.in_cell = False
            cell_text = re.sub(r"\s+", " ", "".join(self.current_cell)).strip()
            self.current_row.append(cell_text)
        elif t == "tr":
            if self.current_row:
                self.table_rows.append(self.current_row)
        elif t == "table":
            self.in_table = False
            if self.table_rows:
                col_count = max(len(r) for r in self.table_rows)
                lines = []
                for idx, row in enumerate(self.table_rows):
                    padded = row + [""] * (col_count - len(row))
                    lines.append("| " + " | ".join(padded) + " |")
                    if idx == 0:
                        lines.append("| " + " | ".join(["---"] * col_count) + " |")
                self.parts.append("\n" + "\n".join(lines) + "\n\n")

    def handle_data(self, data: str) -> None:
        self._emit(data)

    def get_markdown(self) -> str:
        raw = html_lib.unescape("".join(self.parts))
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip() + "\n"


def html_to_markdown(html_str: str) -> str:
    parser = _HtmlToMarkdownParser()
    parser.feed(html_str or "")
    return parser.get_markdown()


def _set_cell_shading(cell: Any, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tc_pr.append(shd)


def _set_table_borders(table: Any, border_color: str = "94A3B8", sz: str = "4", none: bool = False) -> None:
    tbl_pr = table._tbl.tblPr
    val = "none" if none else "single"
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:left w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:bottom w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:right w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:insideH w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f'<w:insideV w:val="{val}" w:sz="{sz}" w:space="0" w:color="{border_color}"/>'
        f"</w:tblBorders>"
    )
    tbl_pr.append(borders)


def _hex_to_rgb_tuple(hex_color: str, fallback: tuple[int, int, int] = (0x00, 0x7A, 0x5E)) -> tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 6 and re.match(r"^[0-9A-Fa-f]{6}$", s):
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return fallback


def _decode_raster_logo_stream(data_url: str) -> Optional[io.BytesIO]:
    m = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\s]+)$", (data_url or "").strip(), re.IGNORECASE)
    if not m:
        return None
    fmt = m.group(1).lower()
    try:
        raw_bytes = base64.b64decode(m.group(2))
    except Exception:
        return None
    if not raw_bytes:
        return None
    if fmt == "webp":
        try:
            from PIL import Image  # type: ignore

            img = Image.open(io.BytesIO(raw_bytes))
            out_buf = io.BytesIO()
            img.save(out_buf, format="PNG")
            out_buf.seek(0)
            return out_buf
        except Exception:
            return None
    return io.BytesIO(raw_bytes)


def _add_corporate_letterhead_docx(
    doc: DocxDocument,
    branding: Optional[dict[str, Any]] = None,
    html_str: str = "",
) -> None:
    b = branding or {}
    accent_hex = str(b.get("accent_color") or "#007A5E").strip().lstrip("#")
    if not re.match(r"^[0-9A-Fa-f]{6}$", accent_hex):
        accent_hex = "007A5E"
    hashtag = str(b.get("hashtag") or "#NET ZERO TO SUSTAINABILITY").strip()
    try:
        logo_height = max(24, min(72, int(b.get("logo_height") or 42)))
    except (TypeError, ValueError):
        logo_height = 42

    logo_data_url = str(b.get("logo_data_url") or "").strip()
    if not logo_data_url and html_str:
        img_m = re.search(
            r'<img[^>]*class="[^"]*corp-logo-img[^"]*"[^>]*src="(data:image/[^"]+)"',
            html_str,
            re.IGNORECASE,
        )
        if img_m:
            logo_data_url = html_lib.unescape(img_m.group(1))

    tbl = doc.add_table(rows=1, cols=2)
    tbl.autofit = True
    tbl_pr = tbl._tbl.tblPr
    tbl_pr.append(
        parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            '<w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            '<w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            f'<w:bottom w:val="single" w:sz="12" w:space="0" w:color="{accent_hex}"/>'
            '<w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            '<w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            '<w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            "</w:tblBorders>"
        )
    )
    left_p = tbl.cell(0, 0).paragraphs[0]
    img_stream = _decode_raster_logo_stream(logo_data_url) if logo_data_url else None
    embedded_image = False
    if img_stream is not None:
        try:
            pic_run = left_p.add_run()
            pic_run.add_picture(img_stream, height=Inches(max(0.32, min(0.75, logo_height / 96.0))))
            embedded_image = True
        except Exception:
            embedded_image = False

    if not embedded_image:
        r1 = left_p.add_run("Poonphol")
        r1.bold = True
        r1.font.name = "Prompt"
        r1.font.size = Pt(14)
        r1.font.color.rgb = RGBColor(0x0E, 0x6B, 0x47)

        r2 = left_p.add_run(" group")
        r2.bold = True
        r2.font.name = "Prompt"
        r2.font.size = Pt(11)
        r2.font.color.rgb = RGBColor(0xC9, 0xA2, 0x27)

        r_sep = left_p.add_run("  |  ")
        r_sep.font.name = "Prompt"
        r_sep.font.size = Pt(11)
        r_sep.font.color.rgb = RGBColor(0xA1, 0xA1, 0xAA)

        r3 = left_p.add_run("กุ๊ก COOK")
        r3.bold = True
        r3.font.name = "Prompt"
        r3.font.size = Pt(13)
        r3.font.color.rgb = RGBColor(0xC8, 0x1D, 0x25)

    right_p = tbl.cell(0, 1).paragraphs[0]
    right_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r4 = right_p.add_run(hashtag)
    r4.bold = True
    r4.font.name = "Prompt"
    r4.font.size = Pt(10)
    rr, gg, bb = _hex_to_rgb_tuple(accent_hex)
    r4.font.color.rgb = RGBColor(rr, gg, bb)

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(4)


class _HtmlToDocxBuilder(HTMLParser):
    def __init__(self, doc: DocxDocument, is_corporate: bool = False, banner_hex: str = "D6EEF8") -> None:
        super().__init__()
        self.doc = doc
        self.is_corporate = is_corporate
        self.banner_hex = banner_hex if re.match(r"^[0-9A-Fa-f]{6}$", banner_hex or "") else "D6EEF8"
        self.current_para: Any = None
        self.bold = False
        self.italic = False
        self.underline = False
        self.list_stack: list[str] = []
        self.in_table = False
        self.table_class = ""
        self.table_rows: list[tuple[str, list[tuple[bool, str]]]] = []
        self.current_row_class = ""
        self.current_row: list[tuple[bool, str]] = []
        self.current_cell_is_th = False
        self.current_cell: list[str] = []
        self.in_cell = False
        self.skip_depth = 0
        self.div_stack: list[str] = []
        self.banner_buf: list[str] = []
        self.in_banner = False
        self.sign_dual_cols: list[list[str]] = []
        self.in_sign_dual = False
        self.in_sign_dual_col = False
        self.current_sign_col: list[str] = []
        self.highlight: Optional[Any] = None
        self.span_stack: list[bool] = []
        self.unsure_depth = 0

    def _active_div_classes(self) -> set[str]:
        classes: set[str] = set()
        for cls_str in self.div_stack:
            for c in cls_str.split():
                classes.add(c)
        return classes

    def _ensure_para(self, style: Optional[str] = None) -> Any:
        if self.current_para is None:
            if style:
                try:
                    self.current_para = self.doc.add_paragraph(style=style)
                except KeyError:
                    self.current_para = self.doc.add_paragraph()
            else:
                self.current_para = self.doc.add_paragraph()
            active = self._active_div_classes()
            if "corp-sign-block" in active or "corp-date" in active:
                self.current_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            elif "corp-doc-title" in active or "corp-doc-dept" in active:
                self.current_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        return self.current_para

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        cls = attr_map.get("class", "")
        cls_tokens = set(cls.split())

        if self.skip_depth > 0:
            self.skip_depth += 1
            return

        if "a4-page-break" in cls_tokens:
            self.doc.add_page_break()
            self.current_para = None
            self.skip_depth = 1
            return

        if t == "svg" or "corp-letterhead" in cls_tokens:
            self.skip_depth = 1
            return

        if t == "div":
            self.div_stack.append(cls)
            if "corp-subject-banner" in cls_tokens:
                self.in_banner = True
                self.banner_buf = []
                self.current_para = None
                return
            if "corp-sign-dual" in cls_tokens:
                self.in_sign_dual = True
                self.sign_dual_cols = []
                self.current_para = None
                return
            if self.in_sign_dual and not self.in_sign_dual_col:
                self.in_sign_dual_col = True
                self.current_sign_col = []
                return
            if "corp-doc-title" in cls_tokens:
                p = self.doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                self.current_para = p
                self.bold = True
                self.underline = True
                return
            if "corp-doc-dept" in cls_tokens:
                p = self.doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                self.current_para = p
                self.bold = True
                return
            if "corp-date" in cls_tokens:
                p = self.doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                self.current_para = p
                return
            if "corp-sign-block" in cls_tokens:
                self.current_para = None
                return
            return

        if self.in_banner or self.in_sign_dual_col:
            if t == "p" and self.in_sign_dual_col:
                self.current_sign_col.append("\n")
            return

        if t in ("h1", "h2", "h3", "h4"):
            level = int(t[1])
            self.current_para = self.doc.add_heading("", level=min(level, 4))
        elif t == "p":
            if not self.in_cell:
                self.current_para = self.doc.add_paragraph()
                active = self._active_div_classes()
                if "corp-sign-block" in active:
                    self.current_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                elif "corp-indent" in cls_tokens:
                    self.current_para.paragraph_format.first_line_indent = Mm(12)
        elif t == "blockquote":
            self.current_para = self.doc.add_paragraph()
            self.italic = True
        elif t == "hr":
            p = self.doc.add_paragraph("─" * 50)
            p.runs[0].font.size = Pt(9)
            self.current_para = None
        elif t == "br":
            if self.in_cell:
                self.current_cell.append("\n")
            elif self.current_para is not None:
                self.current_para.add_run("\n")
        elif t in ("strong", "b"):
            self.bold = True
        elif t in ("em", "i"):
            self.italic = True
        elif t == "u":
            self.underline = True
        elif t == "mark":
            if "hl-green" in cls_tokens:
                self.highlight = WD_COLOR_INDEX.BRIGHT_GREEN
            elif "hl-blue" in cls_tokens:
                self.highlight = WD_COLOR_INDEX.TURQUOISE
            else:
                self.highlight = WD_COLOR_INDEX.YELLOW
        elif t == "span":
            is_unsure = "unsure" in cls_tokens
            self.span_stack.append(is_unsure)
            if is_unsure:
                self.unsure_depth += 1
        elif t == "ul":
            self.list_stack.append("ul")
        elif t == "ol":
            self.list_stack.append("ol")
        elif t == "li":
            kind = self.list_stack[-1] if self.list_stack else "ul"
            style = "List Number" if kind == "ol" else "List Bullet"
            self.current_para = None
            self._ensure_para(style=style)
        elif t == "table":
            self.in_table = True
            self.table_class = cls
            self.table_rows = []
            self.current_para = None
        elif t == "tr":
            self.current_row_class = cls
            self.current_row = []
        elif t in ("th", "td"):
            self.in_cell = True
            self.current_cell_is_th = t == "th"
            self.current_cell = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self.skip_depth > 0:
            self.skip_depth -= 1
            return

        if t == "div":
            cls = self.div_stack.pop() if self.div_stack else ""
            cls_tokens = set(cls.split())
            if "corp-subject-banner" in cls_tokens and self.in_banner:
                self.in_banner = False
                banner_text = re.sub(r"\s+", " ", "".join(self.banner_buf)).strip()
                if banner_text:
                    btbl = self.doc.add_table(rows=1, cols=1)
                    _set_table_borders(btbl, border_color="93C5E2", sz="4", none=False)
                    cell = btbl.cell(0, 0)
                    _set_cell_shading(cell, self.banner_hex)
                    bp = cell.paragraphs[0]
                    bp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    brun = bp.add_run(banner_text)
                    brun.bold = True
                    brun.underline = True
                    brun.font.name = "Prompt"
                    brun.font.size = Pt(12)
                    brun.font.color.rgb = RGBColor(0x11, 0x18, 0x27)
                self.current_para = None
                return
            if self.in_sign_dual_col and "corp-sign-dual" not in cls_tokens:
                self.in_sign_dual_col = False
                col_text = "".join(self.current_sign_col).strip()
                self.sign_dual_cols.append([ln.strip() for ln in col_text.splitlines() if ln.strip()])
                return
            if "corp-sign-dual" in cls_tokens and self.in_sign_dual:
                self.in_sign_dual = False
                if self.sign_dual_cols:
                    stbl = self.doc.add_table(rows=1, cols=len(self.sign_dual_cols))
                    _set_table_borders(stbl, none=True)
                    for idx, lines in enumerate(self.sign_dual_cols):
                        sp = stbl.cell(0, idx).paragraphs[0]
                        sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        sr = sp.add_run("\n".join(lines))
                        sr.font.name = "Prompt"
                        sr.font.size = Pt(10.5)
                self.current_para = None
                return
            if "corp-doc-title" in cls_tokens:
                self.bold = False
                self.underline = False
                self.current_para = None
                return
            if "corp-doc-dept" in cls_tokens:
                self.bold = False
                self.current_para = None
                return
            if "corp-date" in cls_tokens or "corp-sign-block" in cls_tokens:
                self.current_para = None
                return
            return

        if self.in_banner or self.in_sign_dual_col:
            return

        if t in ("h1", "h2", "h3", "h4", "p", "li"):
            if not self.in_cell:
                self.current_para = None
        elif t == "blockquote":
            self.italic = False
            self.current_para = None
        elif t in ("strong", "b"):
            self.bold = False
        elif t in ("em", "i"):
            self.italic = False
        elif t == "u":
            self.underline = False
        elif t == "mark":
            self.highlight = None
        elif t == "span":
            was_unsure = self.span_stack.pop() if self.span_stack else False
            if was_unsure:
                self.unsure_depth = max(0, self.unsure_depth - 1)
                if self.in_cell:
                    self.current_cell.append(" (?)")
                elif self.current_para is not None:
                    mr = self.current_para.add_run(" (?)")
                    mr.bold = True
                    mr.font.name = "Prompt"
                    mr.font.color.rgb = RGBColor(0xEA, 0x58, 0x0C)
        elif t in ("ul", "ol"):
            if self.list_stack:
                self.list_stack.pop()
        elif t in ("th", "td"):
            self.in_cell = False
            cell_text = re.sub(r"\s+", " ", "".join(self.current_cell)).strip()
            self.current_row.append((self.current_cell_is_th, cell_text))
        elif t == "tr":
            if self.current_row:
                self.table_rows.append((self.current_row_class, self.current_row))
        elif t == "table":
            self.in_table = False
            if self.table_rows:
                cols = max(len(r[1]) for r in self.table_rows)
                table = self.doc.add_table(rows=len(self.table_rows), cols=cols)
                is_meta = "corp-meta-table" in self.table_class
                if is_meta:
                    _set_table_borders(table, none=True)
                else:
                    _set_table_borders(table, border_color="94A3B8", sz="4", none=False)

                for r_idx, (r_cls, row) in enumerate(self.table_rows):
                    row_fill = ""
                    if "corp-cat-blue" in r_cls:
                        row_fill = "E8F4FA"
                    elif "corp-cat-peach" in r_cls:
                        row_fill = "FDEEE4"
                    elif "corp-cat-green" in r_cls:
                        row_fill = "E6F5EC"

                    for c_idx in range(cols):
                        is_th, val = row[c_idx] if c_idx < len(row) else (False, "")
                        cell = table.cell(r_idx, c_idx)
                        p = cell.paragraphs[0]
                        run = p.add_run(val)
                        run.font.name = "Prompt"
                        run.font.size = Pt(10.5)
                        if is_meta and c_idx == 0:
                            run.bold = True
                        elif is_th or (not is_meta and r_idx == 0 and any(x[0] for x in row)):
                            run.bold = True
                            if self.is_corporate or "corp-table" in self.table_class:
                                _set_cell_shading(cell, self.banner_hex)
                            else:
                                _set_cell_shading(cell, "F4F4F5")
                        elif row_fill:
                            run.bold = True
                            _set_cell_shading(cell, row_fill)

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        text = html_lib.unescape(data)
        if not text:
            return
        if self.in_banner:
            self.banner_buf.append(text)
            return
        if self.in_sign_dual_col:
            self.current_sign_col.append(text)
            return
        if self.in_cell:
            self.current_cell.append(text)
            return
        if not text.strip() and self.current_para is None:
            return
        para = self._ensure_para()
        run = para.add_run(text)
        run.bold = self.bold
        run.italic = self.italic
        run.underline = self.underline
        if self.highlight is not None:
            run.font.highlight_color = self.highlight
        if self.unsure_depth > 0:
            run.font.color.rgb = RGBColor(0x9A, 0x34, 0x12)
            run.underline = WD_UNDERLINE.DOTTED
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        run.font.name = "Prompt"


def html_to_docx_bytes(
    title: str,
    html_str: str,
    page_orientation: str = "portrait",
    branding: Optional[dict[str, Any]] = None,
) -> bytes:
    doc = DocxDocument()

    section = doc.sections[0]
    if (page_orientation or "portrait").lower() == "landscape":
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width = Mm(297)
        section.page_height = Mm(210)
    else:
        section.orientation = WD_ORIENT.PORTRAIT
        section.page_width = Mm(210)
        section.page_height = Mm(297)
    section.top_margin = Mm(18)
    section.bottom_margin = Mm(18)
    section.left_margin = Mm(20)
    section.right_margin = Mm(20)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Prompt"
    normal_style.font.size = Pt(11)

    raw_html = polish_report_structure(html_str or "")
    b = branding or {}
    banner_hex = str(b.get("banner_color") or "#D6EEF8").strip().lstrip("#")
    is_corp = ("corp-letterhead" in raw_html) or ("NET ZERO TO SUSTAINABILITY" in raw_html)
    if is_corp:
        _add_corporate_letterhead_docx(doc, branding=b, html_str=raw_html)
    elif not re.search(r"<h1\b", raw_html, re.IGNORECASE) and title:
        doc.add_heading(title, level=1)

    builder = _HtmlToDocxBuilder(doc, is_corporate=is_corp, banner_hex=banner_hex)
    builder.feed(raw_html)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
