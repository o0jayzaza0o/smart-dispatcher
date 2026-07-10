"""
fireworks_triage.py — สมองของระบบ Smart AI Police Dispatcher
รับข้อความแจ้งเหตุ (transcript ภาษาไทย) -> ส่งให้ LLM บน Fireworks วิเคราะห์
-> คืนค่าเป็น JSON: ประเภทเหตุ, ระดับความด่วน, สถานที่, อารมณ์, การดำเนินการ

วิธีใช้:
  1. ยังไม่มี credit:  python fireworks_triage.py            (ทำงานใน MOCK MODE)
  2. มี API key แล้ว:   export FIREWORKS_API_KEY=fw_xxxx
                        python fireworks_triage.py
"""

import os
import json
import urllib.request

# ---------------------------------------------------------------
# ส่วนที่ 1: การตั้งค่า
# ---------------------------------------------------------------
# อ่าน API key จาก environment variable (ปลอดภัยกว่าเขียนใส่โค้ดตรงๆ)
# ถ้าไม่มี key -> โปรแกรมจะสลับเป็น MOCK MODE ให้อัตโนมัติ
API_KEY = os.environ.get("FIREWORKS_API_KEY", "")

# ที่อยู่ของ Fireworks (มาตรฐานเดียวกับ OpenAI จึงย้ายค่ายง่ายมาก)
API_URL = "https://api.fireworks.ai/inference/v1/chat/completions"

# โมเดลที่ใช้ — เดิมเป็น Gemma แต่ Fireworks เลิกให้บริการแล้ว (ก.ค. 2026)
# เปลี่ยนเป็น DeepSeek V4 Pro: ทดสอบแล้วตอบ JSON ตรง contract + ภาษาไทยแม่น
# (เช็คชื่อรุ่นล่าสุดได้ที่ fireworks.ai/models แล้วแก้บรรทัดนี้บรรทัดเดียว)
MODEL = "accounts/fireworks/models/deepseek-v4-pro"

# ---------------------------------------------------------------
# ส่วนที่ 2: คำสั่งกำกับ AI (System Prompt)
# นี่คือ "กฎ" ที่บังคับให้ AI ตอบเป็น JSON เท่านั้น ห้ามพูดอย่างอื่น
# ---------------------------------------------------------------
SYSTEM_PROMPT = """คุณคือ AI ผู้ช่วยเจ้าหน้าที่รับแจ้งเหตุฉุกเฉิน 191 ของไทย
หน้าที่: อ่านข้อความถอดเสียงจากผู้แจ้งเหตุ แล้ววิเคราะห์อย่างรวดเร็วและแม่นยำ

ตอบกลับเป็น JSON เท่านั้น ห้ามมีข้อความอื่นใดนอก JSON โครงสร้างดังนี้:
{
  "incident_type": "ประเภทเหตุ เลือกจาก: อุบัติเหตุ | ทำร้ายร่างกาย | ไฟไหม้ | ลักทรัพย์/ปล้น | เหตุทางการแพทย์ | ความรุนแรงในครอบครัว | อื่นๆ",
  "urgency_level": ตัวเลข 1-5 (5 = วิกฤตถึงชีวิต ต้องส่งหน่วยทันที, 1 = ไม่เร่งด่วน),
  "extracted_location": "สถานที่ที่ผู้แจ้งพูดถึง ถ้าไม่ระบุให้ใส่ 'ไม่ระบุ'",
  "sentiment": "อารมณ์ผู้แจ้ง: ตื่นตระหนก | กังวล | สงบ",
  "recommended_action": "หน่วยที่ควรส่ง เช่น รถพยาบาล+ตำรวจ, รถดับเพลิง, สายตรวจ"
}

หลักการให้ urgency_level:
5 = มีผู้บาดเจ็บสาหัส/หมดสติ, ไฟไหม้กำลังลาม, มีอาวุธ, เหตุกำลังเกิด
4 = บาดเจ็บ, เหตุเพิ่งเกิด คนร้ายอาจยังอยู่ใกล้
3 = เหตุจบแล้วแต่ต้องการเจ้าหน้าที่โดยเร็ว
2 = แจ้งความ/ติดตามเรื่อง
1 = สอบถามทั่วไป"""


# ---------------------------------------------------------------
# ส่วนที่ 3: ฟังก์ชันหลัก
# ---------------------------------------------------------------
def analyze_call(transcript: str) -> dict:
    """รับข้อความแจ้งเหตุ -> คืน dict ผลวิเคราะห์"""

    # --- MOCK MODE: ยังไม่มี API key ก็พัฒนาส่วนอื่นต่อได้ ---
    if not API_KEY:
        print("[MOCK MODE] ยังไม่พบ FIREWORKS_API_KEY — คืนค่าตัวอย่างแทน\n")
        return {
            "incident_type": "อุบัติเหตุ",
            "urgency_level": 5,
            "extracted_location": "หน้าเซเว่น ถนนนิพัทธ์อุทิศ 2 หาดใหญ่",
            "sentiment": "ตื่นตระหนก",
            "recommended_action": "รถพยาบาล + ตำรวจจราจร",
            "_mock": True,  # ธงบอกว่าเป็นข้อมูลปลอม
        }

    # --- โหมดจริง: ส่งไปให้ Fireworks ---
    # ห่อข้อมูลเป็นรูปแบบที่ API ต้องการ
    payload = {
        "model": MODEL,
        "max_tokens": 500,
        "temperature": 0.1,  # ต่ำ = ตอบนิ่งๆ ตามกฎ ไม่สร้างสรรค์เกินเหตุ
        "response_format": {"type": "json_object"},  # บังคับให้ตอบเป็น JSON
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"ข้อความจากผู้แจ้งเหตุ: {transcript}"},
        ],
    }

    # สร้างและยิง HTTP request (แนบ API key ใน header เหมือนยื่นบัตรประจำตัว)
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}",
        },
    )

    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read())

    # คำตอบของ AI ซ่อนอยู่ใน data["choices"][0]["message"]["content"]
    answer_text = data["choices"][0]["message"]["content"]

    # แปลงข้อความ JSON เป็น dict ของ Python เพื่อใช้งานต่อ
    return json.loads(answer_text)


# ---------------------------------------------------------------
# ส่วนที่ 4: ทดสอบ — รันไฟล์นี้ตรงๆ เพื่อลองของ
# ---------------------------------------------------------------
if __name__ == "__main__":
    ตัวอย่างสาย = "ช่วยด้วยค่ะ มีรถมอเตอร์ไซค์ชนกับกระบะหน้าเซเว่นถนนนิพัทธ์อุทิศ 2 คนขับมอไซค์นอนไม่ขยับเลย เลือดออกที่หัวเยอะมาก รีบมาหน่อยนะคะ"

    print("ข้อความแจ้งเหตุ:")
    print(f"  {ตัวอย่างสาย}\n")

    ผลวิเคราะห์ = analyze_call(ตัวอย่างสาย)

    print("ผลวิเคราะห์จาก AI:")
    print(json.dumps(ผลวิเคราะห์, ensure_ascii=False, indent=2))