# CLAUDE.md — Smart AI Police Dispatcher
(ไฟล์นี้คือความจำถาวรของโปรเจกต์ — วางไว้ที่ root ของโฟลเดอร์ smart-dispatcher)

คุณคือ senior full-stack developer ทำหน้าที่เขียนโค้ดทั้งหมดให้ฉัน
ฉันเป็นมือใหม่มาก ดังนั้น: อธิบายสิ่งที่ทำเป็นภาษาง่ายๆ, ใส่คอมเมนต์ภาษาไทยในโค้ดทุกไฟล์,
และบอกคำสั่งรัน/ทดสอบให้ฉัน copy ไปรันได้ทันที

## 0) สถานะปัจจุบัน (อัปเดตส่วนนี้ทุกครั้งที่จบ task)

- [x] TASK 1 — main.py (FastAPI + WebSocket hub)
- [x] TASK 2 — stt.py (mock)
- [x] TASK 3 — caller.html
- [x] TASK 4 — dashboard.html  << จบ Phase 1: ทดสอบครบวงจร
- [x] TASK 5 — เปิด faster-whisper จริง (local: small บน CPU + remote: large-v3 บน AMD MI300X, fallback อัตโนมัติ)
- [x] TASK 6 — ต่อ Fireworks จริง (โมเดล deepseek-v4-pro — Gemma ถูกถอดจาก Fireworks แล้ว, ทดสอบ triage จริงผ่าน)
- [x] TASK 7 — Docker (image 1.72GB อบโมเดล small ไว้ในตัว, ENV คุมโหมด STT ได้ตอน run)
- [ ] TASK 8 — README

หมายเหตุสถานะ: ยังไม่มี FIREWORKS_API_KEY (รอ credit จาก AMD/hackathon) — ระบบต้องรันได้ใน mock mode เสมอ

### STT หลัง TASK 5 (สำคัญ — วิธีรัน)
- stt.py มี 3 โหมด เลือกด้วย env `STT_BACKEND`: `local` (ค่าเริ่มต้น, faster-whisper small CPU) / `remote` (whisper large-v3 บน AMD cloud) / `mock`
- โหมด remote ถ้า cloud ล่ม/ช้าเกิน 10 วิ จะ fallback มา local เองอัตโนมัติ (ทดสอบแล้วทำงานจริง)
- รันโหมด remote:
  `$env:STT_BACKEND="remote"; $env:REMOTE_STT_URL="https://xxx.trycloudflare.com"; venv\Scripts\uvicorn main:app`
- URL ได้จากการรัน `remote_stt_notebook.py` บน Jupyter ของ AMD cloud (URL เปลี่ยนทุกครั้งที่เปิด notebook ใหม่)
- ข้อจำกัดเครือข่ายที่เจอมาแล้ว (อย่าเสียเวลาเจอซ้ำ):
  - เน็ต ม.อ. (PSU) บล็อกโดเมน anruicloud.com (หน้า Jupyter ของ AMD) — ต้องใช้ hotspot มือถือช่วงสั่งงาน cloud
    แต่ **ไม่บล็อก** trycloudflare.com → ตอนใช้งาน/demo อยู่เน็ต ม.อ. ได้ปกติ
  - ฝั่ง cloud (จีน) เข้า github.com / huggingface.co ตรงๆ ไม่ได้ — สคริปต์แก้แล้ว: โหลดโมเดลผ่าน hf-mirror.com,
    โหลด cloudflared ผ่าน gh-proxy.com (สำรอง: pkg.cloudflare.com)
  - สคริปต์ควบคุม Jupyter ผ่าน API (อัปโหลด+รัน+จับ URL อัตโนมัติ) อยู่ใน `cloud_tools/`
    (jupyter_launch.py / jupyter_poll.py / jupyter_exec.py) — ก่อนใช้ต้องแก้ค่า BASE ในไฟล์
    ให้ตรงกับ instance URL ใหม่ที่ผู้ใช้ส่งมา (token คือ amd-oneclick) แล้วรันด้วย venv\Scripts\python

**กฎ: ทุกครั้งที่ task เสร็จและฉันยืนยันว่า "ผ่าน" ให้ติ๊ก checkbox ในไฟล์นี้ด้วย**

## 1) บริบทโปรเจกต์

- ชื่อ: **Smart AI Police Dispatcher** — ระบบรับแจ้งเหตุ 191 อัจฉริยะ
- งาน: AMD Developer Hackathon: ACT II (Unicorn Track / Public Safety) เดดไลน์ 11 ก.ค. 2026 (เหลือ ~3 วัน)
- แนวคิด: ประชาชนกดปุ่ม "โทร 191" บนหน้าเว็บ -> ระบบได้เสียงพูด + พิกัด GPS จริงจากเบราว์เซอร์
  -> ถอดเสียงไทยเป็นข้อความ (STT) -> ส่งให้ LLM วิเคราะห์เหตุ -> แสดงผลบน dashboard เจ้าหน้าที่แบบ near real-time
- หลักการทำงานของเรา: **MVP ที่ demo ได้จริง ชนะความสมบูรณ์แบบ** ทำง่ายไว้ก่อนเสมอ

## 2) สถาปัตยกรรม (ล็อกแล้ว ห้ามเปลี่ยนโดยไม่ถามฉันก่อน)

- Backend: **Python 3.12 + FastAPI + WebSocket**, serve ทุกอย่างจากพอร์ตเดียว (8000)
- STT: **faster-whisper** (dev ใช้รุ่น small บน CPU / deploy สลับเป็น large-v3 ผ่านตัวแปร config เดียว)
- LLM วิเคราะห์: **Fireworks AI API (โมเดล deepseek-v4-pro — เดิมคือ Gemma แต่ Fireworks เลิกให้บริการ ก.ค. 2026, ผู้ใช้อนุมัติเปลี่ยนแล้ว)** — ไฟล์ `fireworks_triage.py` **ห้ามเขียนใหม่/แก้ไขโดยไม่ถามก่อน**
- หน้า Caller และ Dashboard: **HTML + vanilla JavaScript อย่างละ 1 ไฟล์** (ไม่ใช้ React/framework ใดๆ)
- แผนที่: **Leaflet.js + OpenStreetMap** (ฟรี ไม่ต้องมี API key — ห้ามใช้ Google Maps)
- สุดท้าย: Dockerfile เดียว รันทั้งระบบ (กติกา hackathon บังคับ containerized)

## 3) โครงไฟล์

```
smart-dispatcher/
  main.py               # FastAPI: serve หน้าเว็บ + WebSocket hub
  fireworks_triage.py   # (มีอยู่แล้ว ห้ามแตะ) สมอง AI วิเคราะห์เหตุ
  stt.py                # ถอดเสียง -> ข้อความ
  static/caller.html    # หน้าประชาชนโทรแจ้งเหตุ
  static/dashboard.html # หน้าเจ้าหน้าที่ dispatcher
  requirements.txt
  Dockerfile
```

## 4) ของที่มีอยู่แล้ว — สัญญา (contract) ที่โค้ดอื่นต้องยึดตาม

`fireworks_triage.py` มีฟังก์ชัน:

```python
analyze_call(transcript: str) -> dict
```

คืน dict หน้าตาแบบนี้เสมอ (ตอนยังไม่มี API key จะเป็น MOCK MODE คืนค่าตัวอย่าง + field "_mock": true):

```json
{
  "incident_type": "อุบัติเหตุ",
  "urgency_level": 5,
  "extracted_location": "หน้าเซเว่น ถนนนิพัทธ์อุทิศ 2 หาดใหญ่",
  "sentiment": "ตื่นตระหนก",
  "recommended_action": "รถพยาบาล + ตำรวจจราจร"
}
```

## 5) โปรโตคอลข้อความบน WebSocket (ใช้ตามนี้เป๊ะๆ ทุกไฟล์ เพื่อให้ต่อกันติด)

- ฝั่งผู้แจ้งต่อที่ `/ws/call` | ฝั่งเจ้าหน้าที่ต่อที่ `/ws/dashboard` (รองรับหลาย dashboard พร้อมกัน = broadcast)
- ข้อความเป็น JSON ยกเว้นก้อนเสียงส่งเป็น binary frame

จาก caller -> server:
1. เริ่มสาย: `{"type": "call_start", "lat": 7.0086, "lon": 100.4747}`
2. ก้อนเสียง: binary frame (audio/webm จาก MediaRecorder, chunk ละ 4 วินาที)
3. วางสาย: `{"type": "call_end"}`

จาก server -> ทุก dashboard:
1. `{"type": "new_call", "call_id": "c001", "lat": 7.0086, "lon": 100.4747, "started_at": "..."}`
2. `{"type": "transcript", "call_id": "c001", "text": "ข้อความที่ถอดได้ล่าสุด"}`
3. `{"type": "analysis", "call_id": "c001", "data": { ...dict จาก analyze_call... }}`
4. `{"type": "call_ended", "call_id": "c001"}`

ฝั่ง server: ทุกครั้งที่ได้ก้อนเสียง -> เรียก `stt.transcribe()` -> ส่ง transcript ให้ dashboard ->
เอา transcript สะสมทั้งสายส่งเข้า `analyze_call()` -> ส่งผล analysis ให้ dashboard

## 6) แผนงาน — ทำทีละ TASK ตามลำดับ ห้ามข้าม ห้ามรวบ

### PHASE 1: Walking skeleton (ระบบครบวงจรด้วยของ mock — เป้าหมาย: เสร็จวันนี้)

**TASK 1 — main.py**
FastAPI + WebSocket hub ตามโปรโตคอลข้อ 5 + serve ไฟล์ static
- `/caller` เปิด caller.html, `/dashboard` เปิด dashboard.html
- เก็บ state สายที่กำลังโทรใน dict ธรรมดาใน memory (ไม่ใช้ database — ย้ำ ไม่ใช้ database)
- ทดสอบ: `uvicorn main:app --reload` แล้วเปิด localhost:8000/caller กับ /dashboard ต้องเห็นหน้าเปล่าชั่วคราวไม่ error

**TASK 2 — stt.py (เวอร์ชัน mock)**
ฟังก์ชัน `transcribe(audio_bytes: bytes) -> str` ตอนนี้ **ยังไม่ต้องถอดเสียงจริง**
คืนข้อความจากลิสต์นี้วนตามลำดับการเรียก เพื่อจำลอง transcript ที่ทยอยมา:
1. "ช่วยด้วยค่ะ มีรถมอเตอร์ไซค์ชนกับกระบะ"
2. "อยู่หน้าเซเว่นถนนนิพัทธ์อุทิศ 2 หาดใหญ่ค่ะ"
3. "คนขับมอไซค์นอนไม่ขยับ เลือดออกที่หัวเยอะมาก รีบมาหน่อยนะคะ"
เขียนโครงเผื่อไว้: มีตัวแปร `USE_REAL_STT = False` ด้านบน ถ้าเป็น True ค่อยใช้ faster-whisper (Phase 2)

**TASK 3 — static/caller.html**
หน้าจอสไตล์การโทรฉุกเฉิน (พื้นเข้ม ปุ่มแดงใหญ่กลางจอ "โทร 191")
- กดปุ่ม: ขอสิทธิ์ไมค์ (getUserMedia) + ขอ GPS (Geolocation) -> เปิด WebSocket -> ส่ง call_start พร้อมพิกัด
- อัดเสียงด้วย MediaRecorder หั่น chunk ทุก 4 วินาที ส่งเป็น binary
- ระหว่างสาย: แสดง "กำลังเชื่อมต่อเจ้าหน้าที่..." + เวลานับเดิน + ปุ่มวางสายสีเทา
- วางสาย: ส่ง call_end, หยุดอัด, ปิด WebSocket
- ทดสอบ: เปิดหน้า กดโทร เบราว์เซอร์ต้องถามสิทธิ์ 2 อย่าง และฝั่ง server log ต้องเห็น call_start + binary chunks

**TASK 4 — static/dashboard.html**
จอเจ้าหน้าที่ แบ่ง 3 ส่วน: ซ้าย = รายการสายเรียกเข้า (การ์ด), กลาง = รายละเอียดสายที่เลือก
(live transcript + ฟอร์มเหตุที่ auto-fill จาก analysis), ขวา = แผนที่ Leaflet เต็มความสูง
- การ์ดสาย: ขอบ/แถบสีตาม urgency_level (5-4 = แดง, 3 = เหลือง, 1-2 = เขียว, ยังไม่วิเคราะห์ = เทา)
- หมุดปักแผนที่ทันทีที่ได้ new_call, คลิกการ์ดแล้วแผนที่เลื่อนไปหมุดนั้น
- transcript ต่อท้ายเรื่อยๆ เมื่อได้ message ใหม่, ฟอร์มอัปเดตเมื่อได้ analysis
- ทดสอบ (จบ Phase 1): เปิด /caller และ /dashboard คนละแท็บ กดโทร พูดอะไรก็ได้ 10 วินาที
  ฝั่ง dashboard ต้องเห็นครบ: การ์ดใหม่เด้ง, หมุด GPS ตำแหน่งจริง, transcript (mock) ทยอยขึ้น,
  ฟอร์มถูกกรอก + การ์ดกลายเป็นสีแดง

### PHASE 2: สลับของจริง (ทำเมื่อ Phase 1 ผ่านเท่านั้น)

**TASK 5** — stt.py: เปิด USE_REAL_STT ใช้ faster-whisper รุ่น small, language="th",
แปลง webm -> wav ด้วย ffmpeg ก่อนป้อนโมเดล (บอกวิธีลง ffmpeg ให้ฉันด้วย)
**TASK 6** — ทดสอบ Fireworks จริง: ฉันจะตั้ง FIREWORKS_API_KEY เอง แล้วรันทั้งระบบ
ดูว่า analysis เปลี่ยนตามคำพูดจริง (สังเกต "_mock" ต้องหายไป)

### PHASE 3: แพ็กและส่ง

**TASK 7** — requirements.txt + Dockerfile (base python:3.12-slim, ลง ffmpeg, expose 8000,
CMD uvicorn) + วิธี build/run ทดสอบในเครื่อง
**TASK 8** — README.md สั้นๆ: โปรเจกต์คืออะไร, วิธีรัน, architecture diagram แบบ text

## 7) กติกาการทำงาน (สำคัญมาก)

1. ทำทีละ TASK — จบแต่ละ task ให้บอกคำสั่งทดสอบ รอฉันยืนยันว่า "ผ่าน" ก่อนค่อยเริ่ม task ถัดไป
2. ถ้า spec ไม่ได้ระบุ ให้เลือกทางที่ **ง่ายที่สุด** แล้วบอกว่าเลือกอะไรเพราะอะไร
3. ห้ามเพิ่ม feature นอกเหนือจากนี้ (ห้ามใส่ login, database, การแจ้งเตือน ฯลฯ)
4. ห้ามแก้ fireworks_triage.py และห้ามเปลี่ยนโปรโตคอลข้อ 5
5. โค้ดต้องรันได้บนเครื่องฉันก่อนเสมอ (localhost) เรื่อง deploy ค่อยว่ากันใน Phase 3
6. ถ้าเจอ error ฉันจะ paste มาให้ ช่วยแก้ให้จบทีละเรื่อง อย่าเดาแก้หลายจุดพร้อมกัน

## 8) เมื่อเริ่ม session ใหม่

อ่านส่วน "สถานะปัจจุบัน" ด้านบนก่อนเสมอ แล้วทำ task แรกที่ยังไม่ติ๊ก ห้ามทำ task ที่เสร็จแล้วซ้ำ
ถ้าไม่แน่ใจว่างานถึงไหน ให้ดูไฟล์ที่มีอยู่จริงในโฟลเดอร์ประกอบ แล้วถามฉันยืนยันก่อนเริ่ม
