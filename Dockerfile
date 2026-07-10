# Dockerfile — Smart AI Police Dispatcher (รันทั้งระบบในกล่องเดียว)
#
# build:  docker build -t smart-dispatcher .
# run:    docker run --rm -p 8000:8000 smart-dispatcher
# แล้วเปิด http://localhost:8000/caller และ http://localhost:8000/dashboard
#
# ตัวเลือกตอน run (env):
#   -e STT_BACKEND=mock                              → ใช้ transcript ปลอม (demo ไม่ง้อโมเดล)
#   -e STT_BACKEND=remote -e REMOTE_STT_URL=https://xxx.trycloudflare.com
#                                                    → ถอดด้วย whisper large-v3 บน AMD GPU
#   -e FIREWORKS_API_KEY=fw_xxx                      → เปิด AI วิเคราะห์เหตุของจริง

FROM python:3.12-slim

WORKDIR /app

# ลง dependencies ก่อน copy โค้ด — แก้โค้ดแล้ว build ซ้ำจะเร็ว (layer cache)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# อบโมเดล whisper small ลงใน image เลย (~460MB)
# → คน run ไม่ต้องรอโหลดโมเดลตอนเปิดครั้งแรก และ demo ได้แม้ไม่มีเน็ต
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"

# copy โค้ดทั้งหมดของระบบ
COPY main.py stt.py fireworks_triage.py ./
COPY static/ static/

# ค่าเริ่มต้น: ถอดเสียงในเครื่องด้วยโมเดล small
ENV STT_BACKEND=local
# ให้ log โชว์ทันทีไม่ถูก buffer (จะได้ debug ผ่าน docker logs ได้)
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
