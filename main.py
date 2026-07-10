"""
main.py — หัวใจของระบบ Smart AI Police Dispatcher (TASK 1)

ทำหน้าที่ 2 อย่างในพอร์ตเดียว (8000):
  1. เสิร์ฟหน้าเว็บ: /caller (ผู้แจ้งเหตุ) และ /dashboard (เจ้าหน้าที่)
  2. เป็น WebSocket hub เชื่อมผู้แจ้งเหตุกับ dashboard ตามโปรโตคอลใน CLAUDE.md ข้อ 5

วิธีรันทดสอบ:
  cd smart-dispatcher
  venv\\Scripts\\uvicorn main:app --reload
แล้วเปิด http://localhost:8000/caller และ http://localhost:8000/dashboard
"""

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

# console ของ Windows บางเครื่องใช้ encoding เก่า (cp1252) พิมพ์ภาษาไทยไม่ได้แล้วโปรแกรมล่ม
# บังคับให้ log เป็น UTF-8 เสมอ (ถ้าเจอตัวอักษรที่พิมพ์ไม่ได้จริงๆ ให้แทนด้วย ? แทนที่จะพัง)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import stt                                # ตัวถอดเสียง (ตอนนี้เป็น stub รอ TASK 2)
from fireworks_triage import analyze_call  # สมอง AI วิเคราะห์เหตุ (ห้ามแก้ไฟล์นั้น)

app = FastAPI(title="Smart AI Police Dispatcher")

# โฟลเดอร์ static อ้างอิงจากตำแหน่งไฟล์นี้เสมอ (รันจากที่ไหนก็ไม่หลงทาง)
STATIC_DIR = Path(__file__).parent / "static"

# ---------------------------------------------------------------
# ส่วนที่ 1: state ทั้งหมดเก็บใน memory ธรรมดา (ตามกติกา: ไม่ใช้ database)
# ---------------------------------------------------------------
# สายที่กำลังโทรอยู่: call_id -> ข้อมูลของสายนั้น
calls: dict[str, dict] = {}

# ตัวนับสำหรับสร้าง call_id รูปแบบ c001, c002, ...
call_counter = 0

# รายชื่อ dashboard ที่ต่อ WebSocket อยู่ (รองรับหลายจอพร้อมกัน)
dashboard_connections: list[WebSocket] = []


# ---------------------------------------------------------------
# ส่วนที่ 2: เสิร์ฟหน้าเว็บ
# ---------------------------------------------------------------
@app.get("/caller")
async def caller_page():
    """หน้าประชาชนกดโทร 191"""
    return FileResponse(STATIC_DIR / "caller.html")


@app.get("/dashboard")
async def dashboard_page():
    """หน้าเจ้าหน้าที่ dispatcher"""
    return FileResponse(STATIC_DIR / "dashboard.html")


# เผื่อไฟล์ static อื่นๆ ในอนาคต (รูป, ไอคอน ฯลฯ)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ---------------------------------------------------------------
# ส่วนที่ 3: ฝั่ง dashboard — เก็บ connection ไว้เพื่อ broadcast
# ---------------------------------------------------------------
async def broadcast(message: dict):
    """ส่งข้อความ JSON ให้ dashboard ทุกจอที่ต่ออยู่

    ถ้าจอไหนหลุดไปแล้ว (ส่งไม่สำเร็จ) ก็ถอดออกจากรายชื่อเงียบๆ
    """
    text = json.dumps(message, ensure_ascii=False)
    for ws in dashboard_connections[:]:  # วนบนสำเนา เพราะอาจลบระหว่างวน
        try:
            await ws.send_text(text)
        except Exception:
            if ws in dashboard_connections:
                dashboard_connections.remove(ws)


@app.websocket("/ws/dashboard")
async def ws_dashboard(websocket: WebSocket):
    """เจ้าหน้าที่ต่อเข้ามาที่นี่ — แค่รับข้อความ broadcast ไม่ต้องส่งอะไรกลับ"""
    await websocket.accept()
    dashboard_connections.append(websocket)
    print(f"[dashboard] ต่อเข้ามาใหม่ (รวม {len(dashboard_connections)} จอ)")
    try:
        # ค้างรอไว้เฉยๆ จนกว่าจะปิดจอ (dashboard ไม่ส่งข้อความหาเรา)
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        if websocket in dashboard_connections:
            dashboard_connections.remove(websocket)
        print(f"[dashboard] หลุดไป 1 จอ (เหลือ {len(dashboard_connections)} จอ)")


# ---------------------------------------------------------------
# ส่วนที่ 4: ฝั่งผู้แจ้งเหตุ — หัวใจของ hub
# ---------------------------------------------------------------
@app.websocket("/ws/call")
async def ws_call(websocket: WebSocket):
    """ผู้แจ้งเหตุต่อเข้ามาที่นี่ 1 สาย = 1 connection

    ลำดับเหตุการณ์ตามโปรโตคอล:
      1. ได้ JSON call_start (มีพิกัด)  -> แจ้ง dashboard ว่ามีสายใหม่
      2. ได้ binary frame (ก้อนเสียง)   -> ถอดเสียง -> ส่ง transcript -> วิเคราะห์ -> ส่ง analysis
      3. ได้ JSON call_end (หรือสายหลุด) -> แจ้ง dashboard ว่าสายจบ
    """
    global call_counter
    await websocket.accept()

    call_id = None          # ยังไม่มีจนกว่าจะได้ call_start
    full_transcript = ""    # ข้อความสะสมทั้งสาย เอาไว้ส่งให้ AI วิเคราะห์

    try:
        while True:
            message = await websocket.receive()

            # สายหลุดกลางคัน (เบราว์เซอร์ปิด WebSocket)
            if message.get("type") == "websocket.disconnect":
                break

            # --- กรณีข้อความ JSON (call_start / call_end) ---
            if message.get("text") is not None:
                data = json.loads(message["text"])

                if data.get("type") == "call_start":
                    # สร้างรหัสสายใหม่ c001, c002, ...
                    call_counter += 1
                    call_id = f"c{call_counter:03d}"
                    started_at = datetime.now(timezone.utc).isoformat()
                    calls[call_id] = {
                        "lat": data.get("lat"),
                        "lon": data.get("lon"),
                        "started_at": started_at,
                        "transcript": "",
                    }
                    print(f"[call] สายใหม่ {call_id} พิกัด ({data.get('lat')}, {data.get('lon')})")
                    await broadcast({
                        "type": "new_call",
                        "call_id": call_id,
                        "lat": data.get("lat"),
                        "lon": data.get("lon"),
                        "started_at": started_at,
                    })

                elif data.get("type") == "call_end":
                    print(f"[call] สาย {call_id} วางสายแล้ว")
                    break  # ออกจาก loop ไปแจ้ง call_ended ใน finally

            # --- กรณีก้อนเสียง (binary frame) ---
            elif message.get("bytes") is not None:
                if call_id is None:
                    continue  # ยังไม่ call_start ก็ข้ามก้อนเสียงนี้ไป

                audio_bytes = message["bytes"]
                print(f"[call] {call_id} ได้ก้อนเสียง {len(audio_bytes)} bytes")

                # ถอดเสียง (ใช้ to_thread กันไม่ให้บล็อกสายอื่น ตอน Phase 2 โมเดลจริงจะช้า)
                text = await asyncio.to_thread(stt.transcribe, audio_bytes)

                # ก้อนเงียบ/ถอดไม่สำเร็จ ได้ข้อความว่าง -> ข้ามไปเลย
                # (ไม่ส่งบรรทัดเปล่าให้ dashboard และไม่เปลือง AI วิเคราะห์ความเงียบ)
                if not text.strip():
                    continue

                full_transcript = (full_transcript + " " + text).strip()
                calls[call_id]["transcript"] = full_transcript

                # ส่งข้อความล่าสุดให้ dashboard ก่อน (ให้เจ้าหน้าที่เห็นไวๆ)
                await broadcast({
                    "type": "transcript",
                    "call_id": call_id,
                    "text": text,
                })

                # เอาข้อความสะสมทั้งสายส่งให้ AI วิเคราะห์ แล้วส่งผลให้ dashboard
                # กติกาเหล็ก: AI วิเคราะห์พัง (เน็ตล่ม/โมเดลเปลี่ยน/key หมดอายุ)
                # ห้ามทำสายหลุด — transcript ยังต้องไหลต่อ แค่ฟอร์มไม่อัปเดต
                try:
                    analysis = await asyncio.to_thread(analyze_call, full_transcript)
                    await broadcast({
                        "type": "analysis",
                        "call_id": call_id,
                        "data": analysis,
                    })
                except Exception as e:
                    print(f"[triage] วิเคราะห์ไม่สำเร็จ (สายยังไปต่อ): {e}")

    except WebSocketDisconnect:
        pass
    finally:
        # ไม่ว่าสายจบแบบไหน (วางสายเอง/หลุด) ต้องแจ้ง dashboard เสมอ
        if call_id is not None:
            calls.pop(call_id, None)
            await broadcast({"type": "call_ended", "call_id": call_id})
            print(f"[call] ปิดสาย {call_id} เรียบร้อย")
