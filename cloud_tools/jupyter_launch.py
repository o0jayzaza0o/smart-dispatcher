# jupyter_launch.py — ควบคุม Jupyter บน AMD cloud จากเครื่องเรา
# 1) อัปโหลด remote_stt_notebook.py  2) เปิด kernel  3) สั่งรันสคริปต์แบบ background บน cloud
import json
import ssl
import sys
import time
import urllib.request

BASE = "https://radeon-global.anruicloud.com/instances/hf-467-4be2be95"
TOKEN = "amd-oneclick"
HDRS = {"Authorization": "token " + TOKEN, "Content-Type": "application/json"}

# cert ของเว็บนี้ไม่ผ่านการรับรอง (เหมือนที่เบราว์เซอร์เตือน) — ข้ามการตรวจ
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

PROJECT = r"c:\Users\j4ylu\OneDrive\เดสก์ท็อป\polivcd\smart-dispatcher"


def api(method, path, body=None, timeout=60):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, headers=HDRS, method=method, data=data)
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        txt = r.read().decode("utf-8")
        return json.loads(txt) if txt else {}


# ---------- 1) อัปโหลดไฟล์ ----------
src = open(PROJECT + r"\remote_stt_notebook.py", encoding="utf-8").read()
api("PUT", "/api/contents/remote_stt_notebook.py",
    {"type": "file", "format": "text", "content": src})
print("1) upload OK: remote_stt_notebook.py")

# ---------- 2) เปิด kernel ----------
kernel = api("POST", "/api/kernels", {"name": "python3"})
kid = kernel["id"]
print(f"2) kernel OK: {kid}")

# ---------- 3) สั่งรันผ่าน websocket ของ kernel ----------
import uuid

import websocket

ws_url = BASE.replace("https://", "wss://") + f"/api/kernels/{kid}/channels?token={TOKEN}"
ws = websocket.create_connection(ws_url, sslopt={"cert_reqs": ssl.CERT_NONE}, timeout=90)

# โค้ดที่ให้ kernel รัน: เปิดสคริปต์เป็น process แยก (start_new_session = อยู่รอดแม้ kernel ดับ)
# log ทั้งหมดเขียนลงไฟล์ stt_server.log บน cloud — เดี๋ยวเราคอยอ่านไฟล์นี้หา URL
launch_code = (
    "import subprocess, sys\n"
    "logf = open('stt_server.log', 'w')\n"
    "p = subprocess.Popen([sys.executable, '-u', 'remote_stt_notebook.py'],\n"
    "                     stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)\n"
    "print('LAUNCHED_PID', p.pid)\n"
)
session = uuid.uuid4().hex
msg = {
    "header": {"msg_id": uuid.uuid4().hex, "username": "claude", "session": session,
               "msg_type": "execute_request", "version": "5.3", "date": ""},
    "parent_header": {}, "metadata": {},
    "content": {"code": launch_code, "silent": False, "store_history": False,
                "user_expressions": {}, "allow_stdin": False, "stop_on_error": True},
    "channel": "shell",
}
ws.send(json.dumps(msg))

deadline = time.time() + 90
launched = False
while time.time() < deadline:
    try:
        m = json.loads(ws.recv())
    except Exception as e:
        print("ws recv err:", e)
        break
    t = m.get("msg_type", "")
    if t == "stream":
        out = m["content"]["text"].strip()
        print("   kernel:", out)
        if "LAUNCHED_PID" in out:
            launched = True
    elif t == "error":
        print("   kernel ERROR:", "\n".join(m["content"].get("traceback", [])))
        break
    elif t == "execute_reply":
        break
ws.close()

print("3) launch:", "OK" if launched else "FAILED")
sys.exit(0 if launched else 1)
