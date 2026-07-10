r"""
remote_stt_notebook.py — เซิร์ฟเวอร์ถอดเสียง whisper large-v3 บน AMD Developer Cloud (TASK 5 ชั้นที่ 2)

ไฟล์นี้ *ไม่ได้รันบนเครื่องเรา* — เอาไปรันบน Jupyter notebook ของ AMD (GPU MI300X)
มันจะ:
  1. โหลดโมเดล openai/whisper-large-v3 ขึ้น GPU (ROCm มองผ่าน PyTorch เป็น "cuda")
  2. เปิด API จิ๋ว 1 ช่อง: POST /transcribe รับก้อนเสียง webm -> คืน {"text": "..."}
  3. เจาะท่อออกอินเทอร์เน็ตด้วย cloudflared (ฟรี ไม่ต้องสมัคร) แล้วพิมพ์ URL ให้

================================ วิธีใช้ (ทีละขั้น) ================================
1) เข้า Jupyter บน AMD cloud -> อัปโหลดไฟล์นี้ (ปุ่ม Upload) หรือสร้างไฟล์ใหม่แล้ว paste
2) เปิด Terminal ใน Jupyter (File > New > Terminal) แล้วพิมพ์:
       python remote_stt_notebook.py
   (หรือรันในเซลล์ notebook ก็ได้:  !python remote_stt_notebook.py )
3) รอจนขึ้นกรอบ "PUBLIC URL" — copy URL นั้นมา (หน้าตา https://xxxx.trycloudflare.com)
4) ที่เครื่องเรา (Windows) เปิด PowerShell ในโฟลเดอร์โปรเจกต์ แล้วรัน:
       $env:STT_BACKEND="remote"
       $env:REMOTE_STT_URL="https://xxxx.trycloudflare.com"   <- URL ของคุณ
       venv\Scripts\uvicorn main:app
5) ห้ามปิดหน้าต่าง/เซลล์ที่รันไฟล์นี้ ตราบใดที่ยังใช้งานอยู่ (ปิดเมื่อไหร่ URL ตายทันที
   — ไม่เป็นไร ฝั่งเครื่องเราจะสลับไปใช้โมเดล local ให้เองอัตโนมัติ)
====================================================================================
"""

import io
import os
import re
import shutil
import subprocess
import sys
import threading

PORT = 9000  # พอร์ตภายใน notebook (cloudflared จะชี้เข้ามาที่นี่)

# cloud ของ AMD (anruicloud) อยู่หลังกำแพงเน็ตจีน: เข้า huggingface.co / github.com ตรงๆ ไม่ได้
# ให้โหลดโมเดลผ่านกระจก hf-mirror.com แทน (ต้องตั้งก่อน import transformers)
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")


# ---------------------------------------------------------------
# ขั้นที่ 0: ติดตั้งของที่ขาด (image ของ AMD มี torch/transformers อยู่แล้ว)
# ---------------------------------------------------------------
def ensure_deps():
    """ลง fastapi/uvicorn ถ้ายังไม่มี + เช็ค ffmpeg (ใช้แกะไฟล์ webm)"""
    try:
        import fastapi, uvicorn  # noqa: F401
    except ImportError:
        print("[setup] กำลังติดตั้ง fastapi + uvicorn ...")
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "fastapi", "uvicorn"], check=True)

    if shutil.which("ffmpeg") is None:
        print("[setup] ไม่พบ ffmpeg — กำลังติดตั้งผ่าน apt (ใช้แกะไฟล์เสียง webm)...")
        subprocess.run("apt-get update -qq && apt-get install -y -qq ffmpeg", shell=True, check=True)
    print("[setup] dependencies ครบแล้ว")


def ensure_cloudflared():
    """ดาวน์โหลดโปรแกรม cloudflared (ตัวเจาะท่อออกเน็ต) ถ้ายังไม่มี

    GitHub โดนบล็อกจาก cloud นี้ — ลอง 2 แหล่งสำรองที่เช็คแล้วว่าเข้าถึงได้:
      1. gh-proxy.com (ประตูอ้อมเข้า GitHub)
      2. pkg.cloudflare.com (คลังแพ็กเกจทางการของ Cloudflare ผ่าน apt)
    """
    # ไฟล์ที่ค้างจากรอบก่อนอาจเป็นไฟล์เสีย (โหลดไม่สำเร็จ) — เชื่อเฉพาะไฟล์ที่ขนาดสมจริง (~40MB)
    if os.path.exists("./cloudflared"):
        if os.path.getsize("./cloudflared") > 10_000_000:
            os.chmod("./cloudflared", 0o755)
            return
        os.remove("./cloudflared")  # ไฟล์เสีย ทิ้งแล้วโหลดใหม่
    if shutil.which("cloudflared"):
        return
    gh = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"

    print("[setup] ดาวน์โหลด cloudflared ผ่าน gh-proxy.com ...")
    r = subprocess.run(["curl", "-fsSL", "-m", "120", "-o", "cloudflared", f"https://gh-proxy.com/{gh}"])
    if r.returncode == 0 and os.path.exists("cloudflared") and os.path.getsize("cloudflared") > 10_000_000:  # ไฟล์จริง ~40MB
        os.chmod("cloudflared", 0o755)
        print("[setup] cloudflared พร้อมใช้ (gh-proxy)")
        return

    print("[setup] gh-proxy ไม่สำเร็จ — ลองติดตั้งจาก pkg.cloudflare.com ผ่าน apt ...")
    subprocess.run(
        "curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg -o /usr/share/keyrings/cloudflare-main.gpg"
        " && echo 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared jammy main'"
        " > /etc/apt/sources.list.d/cloudflared.list"
        " && apt-get update -qq && apt-get install -y -qq cloudflared",
        shell=True, check=True)
    # ลงผ่าน apt จะเรียกใช้ได้จาก PATH เลย — ทำ symlink ไว้ให้โค้ดส่วนอื่นเรียก ./cloudflared ได้เหมือนกัน
    if not os.path.exists("./cloudflared"):
        os.symlink(shutil.which("cloudflared"), "./cloudflared")
    print("[setup] cloudflared พร้อมใช้ (apt)")


# ---------------------------------------------------------------
# ขั้นที่ 1: โหลด whisper large-v3 ขึ้น GPU
# ---------------------------------------------------------------
def load_model():
    import torch
    from transformers import pipeline

    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    print(f"[model] กำลังโหลด openai/whisper-large-v3 ลง {device} "
          "(ครั้งแรกดาวน์โหลด ~3 GB รอสักครู่)...")
    asr = pipeline(
        "automatic-speech-recognition",
        model="openai/whisper-large-v3",
        torch_dtype=torch.float16,   # ครึ่ง precision = เร็วขึ้น กิน VRAM น้อยลง
        device=device,
    )
    print("[model] โหลดเสร็จ — วอร์มเครื่องด้วยเสียงเงียบ 1 รอบ (กันก้อนแรกช้าเกิน timeout)...")
    import numpy as np
    asr({"array": np.zeros(16000, dtype=np.float32), "sampling_rate": 16000},
        generate_kwargs={"language": "th", "task": "transcribe"})
    print("[model] วอร์มเสร็จ พร้อมถอดเสียง!")
    return asr


# ---------------------------------------------------------------
# ขั้นที่ 2: API จิ๋ว — POST /transcribe รับเสียงดิบ คืนข้อความ
# ---------------------------------------------------------------
def build_app(asr):
    import asyncio
    from fastapi import FastAPI, Request

    app = FastAPI(title="Remote STT — whisper large-v3 on AMD MI300X")
    gpu_lock = threading.Lock()  # ถอดทีละก้อน กัน GPU ตีกันเวลาเสียงมาพร้อมกัน

    def run_asr(audio_bytes: bytes) -> str:
        with gpu_lock:
            result = asr(
                audio_bytes,  # transformers ใช้ ffmpeg แกะ webm ให้เอง
                generate_kwargs={"language": "th", "task": "transcribe"},
            )
        return result["text"].strip()

    @app.get("/")
    async def health():
        """เอาไว้เช็คว่าเซิร์ฟเวอร์ยังอยู่ (เปิด URL ในเบราว์เซอร์ได้)"""
        return {"status": "ok", "model": "whisper-large-v3", "gpu": True}

    @app.post("/transcribe")
    async def transcribe(request: Request):
        audio_bytes = await request.body()
        if not audio_bytes:
            return {"text": ""}
        try:
            text = await asyncio.to_thread(run_asr, audio_bytes)
            print(f"[stt] {len(audio_bytes)} bytes -> \"{text}\"")
            return {"text": text}
        except Exception as e:
            print(f"[stt] ถอดไม่สำเร็จ: {e}")
            return {"text": ""}

    return app


# ---------------------------------------------------------------
# ขั้นที่ 3: รันทุกอย่าง — uvicorn ใน thread + cloudflared โชว์ URL
# ---------------------------------------------------------------
def main():
    ensure_deps()
    ensure_cloudflared()
    asr = load_model()
    app = build_app(asr)

    # เปิดเว็บเซิร์ฟเวอร์ใน thread แยก (main thread เอาไว้อ่าน log ของ cloudflared)
    import uvicorn
    threading.Thread(
        target=lambda: uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning"),
        daemon=True,
    ).start()

    # เปิดท่อสาธารณะ แล้วคอยจับ URL จาก log มาโชว์ใหญ่ๆ
    print("[tunnel] กำลังเปิดท่อออกอินเทอร์เน็ต ...")
    proc = subprocess.Popen(
        ["./cloudflared", "tunnel", "--url", f"http://localhost:{PORT}", "--no-autoupdate"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    for line in proc.stdout:
        m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
        if m:
            url = m.group(0)
            print("\n" + "=" * 60)
            print("  PUBLIC URL (copy ไปใส่ REMOTE_STT_URL ที่เครื่องคุณ):")
            print(f"  {url}")
            print("=" * 60 + "\n")
            print("เซิร์ฟเวอร์ทำงานอยู่ — ห้ามปิดหน้าต่างนี้ (กด Ctrl+C เพื่อหยุด)")
    proc.wait()


if __name__ == "__main__":
    main()
