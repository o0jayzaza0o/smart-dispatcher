"""
stt.py — ตัวถอดเสียงเป็นข้อความ (Speech-to-Text) — TASK 5

รองรับ 3 โหมด เลือกผ่าน environment variable ชื่อ STT_BACKEND:

  "local"  (ค่าเริ่มต้น) = faster-whisper รุ่น small ถอดในเครื่องนี้เลย (CPU)
  "remote"               = ส่งเสียงไปถอดบน AMD cloud (whisper large-v3 บน GPU MI300X)
                           ถ้า cloud ล่ม/ช้าเกิน 10 วิ จะ fallback มาใช้ local ให้อัตโนมัติ
  "mock"                 = ข้อความปลอม 3 ประโยควนซ้ำ (ไว้ demo โดยไม่ต้องมีโมเดล)

ตัวอย่างการตั้งค่าใน PowerShell ก่อนรันเซิร์ฟเวอร์:
  $env:STT_BACKEND="remote"; $env:REMOTE_STT_URL="https://xxx.trycloudflare.com"
"""

import io
import json
import os
import urllib.request

# ---------------------------------------------------------------
# ค่า config ทั้งหมด อ่านจาก environment variable (มีค่าเริ่มต้นให้หมด)
# ---------------------------------------------------------------
STT_BACKEND = os.getenv("STT_BACKEND", "local").strip().lower()

# รุ่นโมเดลฝั่ง local: dev ใช้ "small" / เครื่องแรงค่อยตั้งเป็น "large-v3"
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")

# URL ของเซิร์ฟเวอร์ถอดเสียงบน AMD cloud (ได้จาก cloudflared ตอนรัน notebook)
REMOTE_STT_URL = os.getenv("REMOTE_STT_URL", "").strip().rstrip("/")

# ถ้า cloud ตอบช้ากว่านี้ (วินาที) ถือว่าใช้ไม่ได้ สลับไป local
REMOTE_TIMEOUT = 10

# สวิตช์เก่าจาก TASK 2 — คงไว้เผื่อโค้ด/เอกสารเดิมอ้างถึง (True เมื่อไม่ใช่ mock)
USE_REAL_STT = STT_BACKEND != "mock"


# ---------------------------------------------------------------
# โหมด MOCK: ลิสต์ข้อความจำลอง 3 ประโยค วนซ้ำไปเรื่อยๆ
# ---------------------------------------------------------------
_MOCK_TRANSCRIPTS = [
    "ช่วยด้วยค่ะ มีรถมอเตอร์ไซค์ชนกับกระบะ",
    "อยู่หน้าเซเว่นถนนนิพัทธ์อุทิศ 2 หาดใหญ่ค่ะ",
    "คนขับมอไซค์นอนไม่ขยับ เลือดออกที่หัวเยอะมาก รีบมาหน่อยนะคะ",
]
_mock_call_count = 0  # นับจำนวนครั้งที่ถูกเรียก ใช้เลือกประโยค


def _transcribe_mock(audio_bytes: bytes) -> str:
    """คืนข้อความจากลิสต์ตามลำดับการเรียก (วนกลับไปประโยคแรกเมื่อครบ 3)"""
    global _mock_call_count
    text = _MOCK_TRANSCRIPTS[_mock_call_count % len(_MOCK_TRANSCRIPTS)]
    _mock_call_count += 1
    return text


# ---------------------------------------------------------------
# โหมด LOCAL: faster-whisper บน CPU (โหลดโมเดลครั้งแรกครั้งเดียว)
# ---------------------------------------------------------------
_local_model = None  # เก็บโมเดลไว้ใช้ซ้ำ ไม่ต้องโหลดใหม่ทุกก้อนเสียง


def _get_local_model():
    """โหลดโมเดลแบบ lazy: โหลดจริงตอนถูกเรียกครั้งแรกเท่านั้น
    (ครั้งแรกสุดของเครื่องจะดาวน์โหลดไฟล์โมเดล ~460 MB จาก HuggingFace อัตโนมัติ)
    """
    global _local_model
    if _local_model is None:
        print(f"[stt] กำลังโหลดโมเดล faster-whisper '{WHISPER_MODEL}' ...")
        from faster_whisper import WhisperModel
        # device="cpu" + int8 = เร็วสุดบน CPU ธรรมดา ความแม่นลดลงน้อยมาก
        _local_model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
        print("[stt] โหลดโมเดลเสร็จ พร้อมถอดเสียง")
    return _local_model


def _transcribe_local(audio_bytes: bytes) -> str:
    """ถอดเสียงในเครื่อง: อ่าน webm ตรงๆ ผ่าน PyAV (ไม่ต้องแปลงไฟล์/ไม่ต้องมี ffmpeg)"""
    segments, _info = _get_local_model().transcribe(
        io.BytesIO(audio_bytes),   # ก้อน webm จากเบราว์เซอร์ ป้อนเป็นไฟล์ในหน่วยความจำ
        language="th",             # บอกโมเดลล่วงหน้าว่าเป็นภาษาไทย (แม่น+เร็วขึ้น)
        beam_size=1,               # ค้นหาแบบเร็วสุด ให้ถอดทันก้อนละ 4 วิ
        vad_filter=True,           # ตัดช่วงเงียบทิ้ง กันโมเดล "มโน" ข้อความจากความเงียบ
    )
    return " ".join(seg.text.strip() for seg in segments).strip()


# ---------------------------------------------------------------
# โหมด REMOTE: ยิงก้อนเสียงไปถอดบน AMD cloud (GPU MI300X)
# ---------------------------------------------------------------
def _transcribe_remote(audio_bytes: bytes) -> str:
    """POST ก้อนเสียงดิบไปที่ {REMOTE_STT_URL}/transcribe แล้วรับ {"text": "..."} กลับมา"""
    req = urllib.request.Request(
        REMOTE_STT_URL + "/transcribe",
        data=audio_bytes,
        headers={"Content-Type": "application/octet-stream"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=REMOTE_TIMEOUT) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str(data.get("text", "")).strip()


# ---------------------------------------------------------------
# ฟังก์ชันหลักที่ main.py เรียก (สัญญาเดิม: รับ bytes -> คืน str เสมอ ห้าม throw)
# ---------------------------------------------------------------
def transcribe(audio_bytes: bytes) -> str:
    """รับก้อนเสียง (bytes) -> คืนข้อความที่ถอดได้ (คืน "" ถ้าเงียบ/ถอดไม่สำเร็จ)"""
    try:
        if STT_BACKEND == "mock":
            return _transcribe_mock(audio_bytes)

        if STT_BACKEND == "remote":
            if not REMOTE_STT_URL:
                print("[stt] STT_BACKEND=remote แต่ยังไม่ได้ตั้ง REMOTE_STT_URL -> ใช้ local แทน")
                return _transcribe_local(audio_bytes)
            try:
                return _transcribe_remote(audio_bytes)
            except Exception as e:
                # cloud ล่ม/ช้า/URL หมดอายุ -> demo ต้องไปต่อ สลับมาถอดในเครื่องทันที
                print(f"[stt] remote ใช้ไม่ได้ ({e}) -> fallback มาใช้ local")
                return _transcribe_local(audio_bytes)

        # ค่าเริ่มต้น: local
        return _transcribe_local(audio_bytes)

    except Exception as e:
        # กติกาเหล็ก: ถอดเสียงพังยังไงก็ห้ามทำสายหลุด — คืนข้อความว่างพอ
        print(f"[stt] ถอดเสียงไม่สำเร็จ: {e}")
        return ""
