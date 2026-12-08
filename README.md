# Sarup AI — Smart Summarizer & Corporate A4 Workspace

**Sarup AI** (`v3.0.0`) คือระบบสรุปเอกสารและบันทึกการประชุมด้วย AI ระดับ Production พร้อมพื้นที่แก้ไขเอกสารขนาด A4 แบบ Word Online ที่ออกแบบมาเพื่อการใช้งานจริงในองค์กร รองรับตั้งแต่การอัปโหลดไฟล์เสียงทุกประเภทเพื่อถอดความอัตโนมัติ (Speech-to-Text), การสรุปเอกสารตามเทมเพลตองค์กรจริง (**Poonphol Group / กุ๊ก — `#NET ZERO TO SUSTAINABILITY`**), การเรียนรู้เทมเพลตจากไฟล์เอกสารตัวอย่าง ไปจนถึงระบบตรวจสอบความถูกต้องเทียบต้นฉบับ (Fact Verifier) และการส่งออกเป็นไฟล์ **PDF (Print-Exact)** และ **Microsoft Word (`.docx`)**

- **Production URL:** [https://sarup.nutthawut.dev](https://sarup.nutthawut.dev)
- **AI Backend:** OpenAI-compatible Gateway (`https://ai.nutthawut.dev/v1`, default `qwen2.5:7b` on Colab GPU + Local Ollama failover)
- **Database:** MariaDB / MySQL (`db.nutthawut.dev` — Data Space `sarup_db`) พร้อม SQLite Fallback

---

## ความสามารถหลัก (Key Features)

### 1. เทมเพลตบันทึกข้อความองค์กร (Poonphol Group / กุ๊ก — Primary Default Template)
- **หัวกระดาษองค์กร (Vector SVG + Brand Identity):** โลโก้ `Poonphol group` (เขียว `#0E6B47` + ทอง `#C9A227`) คู่กับตราวงรีสีแดง `กุ๊ก COOK` (`#C81D25`) และแฮชแท็ก `#NET ZERO TO SUSTAINABILITY` (`#007A5E`)
- **2 เทมเพลตหลักปักหมุดอัตโนมัติ:**
  1. `บันทึกข้อความองค์กร (Poonphol Group / กุ๊ก)` *(Primary Default)* — หัวบันทึก, วันที่ พ.ศ. อัตโนมัติ (`{{date_th}}`), ตาราง `เรียน / ผ่าน / สำเนาเวียน`, แถบหัวเรื่องสีฟ้าอ่อน `#D6EEF8`, หัวข้อลำดับ `1.–5.` พร้อมตาราง และบล็อกลงนามชิดขวา (`จึงเรียนมาเพื่อพิจารณา`)
  2. `รายงานสรุปการประชุมและผลการดำเนินงาน (Poonphol Group)` — รองรับตารางเปรียบเทียบแบบแบ่งหมวดสีพาสเทล (`ฟ้าอ่อน / พีชอ่อน / เขียวอ่อน`), ตาราง Action Items และบล็อกลงนามคู่ 2 คอลัมน์
- **สไตล์การเขียนภาษาไทยทางการที่เป็นธรรมชาติ (`corporate_memo`):** ขึ้นต้น `"ตามที่บริษัทฯ ..."` / `"สืบเนื่องจากการประชุม..."`, ย่อหน้าเปิดเรื่อง, หัวข้อย่อยมีคำนำตัวหนา (`ข้อจำกัด:`, `ข้อดี:`, `ข้อเสีย:`, `แนวทางดำเนินการ:`) ปราศจากคำสำนวน AI และอีโมจิ พร้อมระบบ Post-Processor ป้องกันโครงสร้างหัวกระดาษหาย

### 2. ถอดเสียงและสรุปจากไฟล์เสียงทุกประเภท (All-Format Audio Transcription)
- รองรับไฟล์เสียง/วิดีโอทุกนามสกุล: `.mp3`, `.wav`, `.m4a`, `.ogg`, `.webm`, `.aac`, `.flac`, `.mp4`, `.3gp` (สูงสุด `150 MB` แบบ Streaming Upload พร้อมแถบแสดงความคืบหน้า)
- แปลงเสียงเป็น `16kHz mono WAV` ผ่าน **`ffmpeg`** และถอดความอัตโนมัติพร้อม Timestamp `[MM:SS]` ด้วย **`faster-whisper`** (`tiny` int8 CPU, lazy-loaded singleton)
- รองรับทั้ง **ถอดเสียงก่อนสรุป (Transcribe First)** เพื่อตรวจแก้ข้อความก่อนส่งให้ AI, **สรุปตรงจากไฟล์เสียง**, และ **อัดเสียงสดผ่านไมโครโฟน** (Web Speech API)

### 3. อัปโหลดเอกสารตัวอย่างเป็นเทมเพลต (Upload Reference Document as Template)
- รองรับ `.docx`, `.pdf`, `.txt`, `.md` (`POST /api/templates/from-file`)
- แกะโครงสร้างหัวข้อ ลิสต์ และตารางจากไฟล์ `.docx` ตามลำดับจริงแปลงเป็น Semantic HTML เพื่อให้ AI สร้างเอกสารสรุปเลียนแบบรูปแบบขององค์กรได้ทันที

### 4. สรุปเนื้อหาเชิงลึก + ระบบตรวจสอบความถูกต้อง (Deep Summary, Fact Verifier & Auto-Refine)
- **ระดับความละเอียด (`detail_level`):** `concise` (กระชับ), `standard` (มาตรฐาน), `deep` (ละเอียดครบถ้วน — ค่าเริ่มต้น) พร้อมระบบ **Hierarchical Chunking** อัตโนมัติเมื่อต้นฉบับยาวเกิน `9,000` ตัวอักษร
- **โทนภาษา (`tone`):** `corporate_memo` (บันทึกองค์กร Poonphol Style), `human_natural` (ธรรมชาติเหมือนคนเขียน), `executive` (ผู้บริหาร), `team` (ทีมงาน), `academic` (วิชาการ/เทคนิค)
- **Fact & Quality Verifier (`POST /api/documents/{id}/verify`):** ตรวจเทียบเอกสารที่สรุปกับต้นฉบับ/Transcript ให้คะแนน 3 มิติ (`Accuracy`, `Completeness`, `Naturalness`) พร้อมชี้จุดที่ตกหล่น คำเตือน และข้อเสนอแนะ
- **1-Click Auto-Refine (`POST /api/documents/{id}/refine`):** ปรับปรุงเอกสารตามผลตรวจอัตโนมัติพร้อมบันทึก Version Snapshot ให้ย้อนกลับได้ตลอดเวลา
- **Side-by-Side Source Drawer:** เปิดดูต้นฉบับหรือ Transcript เทียบข้างเอกสาร A4 ได้ทันที

### 5. พื้นที่แก้ไขเอกสาร A4, Export PDF/DOCX และ UX ระดับ Production
- **Word Online A4 Workspace:** แก้ไข Rich Text บนกระดาษ A4 จริง, จัดการ Version History (`Restore` ย้อนหลังได้), ลิงก์แชร์แบบ Public Read-Only (`/share/{token}`)
- **Print-Exact PDF (`@media print`):** คงสีหัวกระดาษ แถบหัวเรื่อง `#D6EEF8` และสีตารางครบถ้วนด้วย `print-color-adjust: exact`
- **Branded Microsoft Word (`.docx`):** ส่งออกไฟล์ `.docx` ใช้ฟอนต์ `Prompt` พร้อมหัวกระดาษ 2 คอลัมน์ (`Poonphol group | กุ๊ก COOK` + `#NET ZERO TO SUSTAINABILITY`), แถบหัวเรื่อง/หัวตารางแรเงา `#D6EEF8` และบล็อกลงนาม
- **Editorial Minimal UI:** ใช้ Google Fonts **`Prompt`** ทั้งเว็บ รองรับ Light/Dark Mode และออกแบบ Responsive ครบทุกขนาดหน้าจอ รวมถึง **Samsung Galaxy Z Fold 7 Cover Screen (`<= 520px`)**

---

## สถาปัตยกรรมระบบ (System Architecture)

```mermaid
flowchart LR
    U["User Browser\n(Desktop / Tablet / Fold 7)"] -->|HTTPS| N["Nginx Reverse Proxy\n(sarup.nutthawut.dev\nclient_max_body_size 160M)"]
    N --> F["FastAPI App (Uvicorn)\nPort 8008"]

    F --> A["Audio Engine\nffmpeg + faster-whisper\n(16kHz WAV -> Thai/EN Text)"]
    F --> AI["AI Client\nHierarchical Chunking +\nPoonphol Style Prompt +\nFact Verifier & DOCX Export"]
    AI -->|OpenAI API| GW["AI API Gateway\nai.nutthawut.dev/v1\n(Colab T4 GPU + Local Ollama)"]
    F --> DB["MariaDB / MySQL\ndb.nutthawut.dev\n(sarup_db / SQLite Fallback)"]
```

---

## โครงสร้างโปรเจกต์ (Project Structure)

```text
sarup-ai/
├── app/
│   ├── __init__.py
│   ├── config.py          # โหลด .env, ตั้งค่า DB/AI/JWT/Admin & APP_VERSION (3.0.0)
│   ├── database.py        # Schema, MariaDB/SQLite adapter, Auto-seed เทมเพลต Poonphol Group
│   ├── security.py        # PBKDF2 password hashing, JWT HS256, HttpOnly cookie auth
│   ├── audio_engine.py    # ffmpeg conversion + faster-whisper transcription ([MM:SS])
│   ├── ai_client.py       # Template-guided summarization, Poonphol writing rules, Verifier, Refine, DOCX builder
│   ├── main.py            # FastAPI routes ทั้งหมด + Public Share renderer + Static SPA mount
│   └── static/
│       ├── index.html     # SPA layout (Prompt font, Summarizer, A4 Editor, Templates, History, Verifier Drawer)
│       ├── styles.css     # Class-SS Editorial Minimal UI, Light/Dark mode, Fold 7 CSS, Corporate A4 & @media print
│       └── app.js         # Client state, Audio Upload/Mic, Template Picker, A4 Editor, Verify/Refine & Export
├── requirements.txt       # Python dependencies (FastAPI, PyMySQL, python-docx, pypdf, faster-whisper, etc.)
├── .env.example           # ตัวอย่างค่า Environment Variables
├── .gitignore
└── README.md
```

---

## โครงสร้างฐานข้อมูล (Database Schema)

รองรับทั้ง **MariaDB / MySQL** (`SARUP_STORAGE=mysql`) และ **SQLite** (`SARUP_STORAGE=sqlite`) โดยสร้างตารางให้อัตโนมัติเมื่อเริ่มระบบ (`init_db()`):

| ตาราง (Table) | หน้าที่ |
|---|---|
| `users` | ข้อมูลผู้ใช้งาน, รหัสผ่านแบบ PBKDF2-SHA256 และบทบาท (`admin` / `user`) |
| `templates` | คลังเทมเพลตมาตรฐาน (ปักหมุดเทมเพลตหลัก Poonphol Group) และเทมเพลตที่ผู้ใช้อัปโหลดจากไฟล์ |
| `documents` | เอกสาร A4 ที่สร้างหรือแก้ไข, `content_html`, `share_token`, `is_shared`, `source_type` |
| `document_versions` | ประวัติ Snapshot ของเอกสารทุกครั้งที่บันทึกหรือทำ Auto-Refine เพื่อ Restore ย้อนหลัง |
| `summary_jobs` | บันทึกต้นฉบับ (`source_text`), ผลถอดเสียง (`transcript_text`), โมเดลที่ใช้, Latency และ Metadata |

---

## API Endpoints Reference

### Health & Authentication
| Method | Endpoint | คำอธิบาย |
|---|---|---|
| `GET` | `/api/health` | ตรวจสถานะ Backend, Database และ AI Gateway |
| `POST` | `/api/auth/register` | สมัครสมาชิกใหม่ |
| `POST` | `/api/auth/login` | เข้าสู่ระบบ (ออก JWT HttpOnly Cookie) |
| `POST` | `/api/auth/logout` | ออกจากระบบ |
| `GET` | `/api/auth/me` | ดึงข้อมูลผู้ใช้ปัจจุบัน |

### Audio Transcription & AI Summarizer
| Method | Endpoint | คำอธิบาย |
|---|---|---|
| `POST` | `/api/audio/transcribe` | ถอดเสียงจากไฟล์ทุกประเภท (`multipart/form-data`: `file`, `language`) -> คืน `transcript` + `segments` |
| `POST` | `/api/summarize` | สรุปจาก `text`, `file` (`.pdf/.docx/.txt/.md`), หรือ `audio` รองรับ `detail_level`, `tone`, `template_id` |

### Documents, Versions, Verification & Export
| Method | Endpoint | คำอธิบาย |
|---|---|---|
| `GET` | `/api/documents` | รายการเอกสารทั้งหมดของผู้ใช้ (รองรับค้นหา/กรอง) |
| `POST` | `/api/documents` | สร้างเอกสารเปล่าหรือจากเทมเพลต |
| `GET` | `/api/documents/{id}` | อ่านเอกสารพร้อม `source_text`, `transcript_text` และ `summary_meta` |
| `PUT` | `/api/documents/{id}` | บันทึกการแก้ไขเอกสารพร้อมสร้าง Version Snapshot |
| `DELETE` | `/api/documents/{id}` | ลบเอกสาร |
| `GET` | `/api/documents/{id}/versions` | ดูประวัติเวอร์ชันทั้งหมดของเอกสาร |
| `POST` | `/api/documents/{id}/versions/{vid}/restore` | กู้คืนเนื้อหากลับไปยังเวอร์ชันที่เลือก |
| `POST` | `/api/documents/{id}/verify` | ตรวจความถูกต้องเทียบต้นฉบับ (Accuracy / Completeness / Naturalness) |
| `POST` | `/api/documents/{id}/refine` | ปรับปรุงเอกสารอัตโนมัติตามผลตรวจ + บันทึก Snapshot ใหม่ |
| `POST` | `/api/documents/{id}/share` | เปิด/ปิดลิงก์แชร์สาธารณะ (`/share/{token}`) |
| `GET` | `/api/documents/{id}/export/docx` | ดาวน์โหลดเอกสารเป็นไฟล์ Microsoft Word (`.docx`) พร้อมรูปแบบองค์กร |
| `GET` | `/share/{token}` | หน้าอ่านและพิมพ์เอกสารแบบ Public Read-Only |

### Templates Library
| Method | Endpoint | คำอธิบาย |
|---|---|---|
| `GET` | `/api/templates` | รายการเทมเพลตทั้งหมด (ปักหมุดเทมเพลตหลัก Poonphol Group อันดับ #1 และ #2) |
| `POST` | `/api/templates` | สร้างเทมเพลตใหม่ |
| `POST` | `/api/templates/from-file` | อัปโหลดไฟล์ตัวอย่าง (`.docx`, `.pdf`, `.txt`, `.md`) เพื่อแปลงเป็นเทมเพลต |
| `DELETE` | `/api/templates/{id}` | ลบเทมเพลตของผู้ใช้ |

---

## การติดตั้งและรันใช้งาน (Setup & Deployment)

### 1. รันบนเครื่องพัฒนา (Local Development)

**ข้อกำหนดเบื้องต้น:** Python 3.10+ และ `ffmpeg` (สำหรับถอดเสียงไฟล์ออดิโอ)

```bash
git clone https://github.com/nutthawut10/sarup-ai.git
cd sarup-ai

python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# Linux / macOS:
# source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
# แก้ไขค่าใน .env (SARUP_AI_API_KEY, SARUP_MYSQL_*, SARUP_JWT_SECRET ฯลฯ)

uvicorn app.main:app --host 127.0.0.1 --port 8008 --reload
```

เปิดใช้งานได้ที่ `http://127.0.0.1:8008`

### 2. การขึ้น Production (Ubuntu + Systemd + Nginx + HTTPS)

1. ติดตั้ง `ffmpeg` และ Python venv บนเซิร์ฟเวอร์:
   ```bash
   sudo apt-get update && sudo apt-get install -y ffmpeg python3-venv
   cd /var/www/apps/sarup-ai
   python3 -m venv venv
   ./venv/bin/pip install -r requirements.txt
   ```
2. ตั้งค่าไฟล์ความลับ `/var/www/apps/sarup-ai/data/.env` (`chmod 600`)
3. ตั้งค่า `systemd` service (`/etc/systemd/system/sarup-ai.service`):
   ```ini
   [Unit]
   Description=Sarup AI — Smart Summarizer & A4 Workspace
   After=network.target

   [Service]
   User=nutthawut10
   Group=www-data
   WorkingDirectory=/var/www/apps/sarup-ai
   ExecStart=/var/www/apps/sarup-ai/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8008 --workers 1
   Restart=always
   RestartSec=3

   [Install]
   WantedBy=multi-user.target
   ```
4. ตั้งค่า Nginx Reverse Proxy พร้อม `client_max_body_size 160M;`, `proxy_request_buffering off;` (รองรับการอัปโหลดไฟล์ขนาดใหญ่สูงสุด 150 MB แบบ Streaming) และ `proxy_read_timeout 600s;` (รองรับการถอดเสียงและสรุปเอกสารยาว) แล้วออก SSL ผ่าน Certbot

---

## ตัวแปรสภาพแวดล้อม (Environment Variables)

| ตัวแปร | ค่าเริ่มต้น | คำอธิบาย |
|---|---|---|
| `SARUP_STORAGE` | `sqlite` | เลือกฐานข้อมูล: `mysql` หรือ `sqlite` |
| `SARUP_MYSQL_HOST` | `db.nutthawut.dev` | Host ของ MariaDB / MySQL |
| `SARUP_MYSQL_PORT` | `3306` | พอร์ตฐานข้อมูล |
| `SARUP_MYSQL_USER` | — | ชื่อผู้ใช้ฐานข้อมูล |
| `SARUP_MYSQL_PASSWORD` | — | รหัสผ่านฐานข้อมูล |
| `SARUP_MYSQL_DB` | `sarup_db` | ชื่อฐานข้อมูล |
| `SARUP_AI_BASE_URL` | `https://ai.nutthawut.dev/v1` | Base URL ของ OpenAI-compatible AI Gateway |
| `SARUP_AI_API_KEY` | — | API Key สำหรับเรียก AI Gateway |
| `SARUP_AI_MODEL` | `qwen2.5:7b` | ชื่อโมเดล LLM เริ่มต้น |
| `SARUP_JWT_SECRET` | *(auto-generated)* | Secret key สำหรับลงนาม JWT Session |
| `SARUP_COOKIE_SECURE` | `true` | บังคับ Secure Cookie (`false` เมื่อทดสอบบน HTTP localhost) |
| `SARUP_ADMIN_USER` | `admin` | ชื่อบัญชีผู้ดูแลระบบเริ่มต้น |
| `SARUP_ADMIN_PASS` | `change_me_strong_password` | รหัสผ่านผู้ดูแลระบบเริ่มต้น (ควรเปลี่ยนทันทีใน `.env`) |
| `SARUP_ADMIN_EMAIL` | `admin@example.com` | อีเมลผู้ดูแลระบบเริ่มต้น |

---

## Tech Stack

- **Backend:** Python, FastAPI, Uvicorn, PyMySQL, SQLite3, PyJWT
- **AI & Audio:** OpenAI-compatible HTTP Client (`httpx`), `faster-whisper` (CTranslate2 int8), `ffmpeg`, `pypdf`, `python-docx`, `beautifulsoup4`
- **Frontend:** Vanilla HTML5 / CSS3 / ES6+ (Zero build bloat), Google Fonts `Prompt`, Responsive CSS Grid/Flexbox (Desktop + Tablet + Fold 7), Native Print PDF (`@media print`)
- **Infrastructure:** Ubuntu 22.04 LTS, Nginx, Certbot SSL, Systemd, MariaDB (`db.nutthawut.dev`), AI Gateway (`ai.nutthawut.dev`)

---

## License

MIT License — พัฒนาและดูแลระบบโดย **nutthawut10**
