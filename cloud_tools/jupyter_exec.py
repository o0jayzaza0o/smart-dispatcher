# jupyter_exec.py — รันโค้ด Python บน kernel ของ AMD cloud แล้วพิมพ์ผลกลับมา
# วิธีใช้: python jupyter_exec.py <ไฟล์โค้ดที่จะส่งไปรัน>
import json
import ssl
import sys
import time
import uuid

import websocket

BASE = "https://radeon-global.anruicloud.com/instances/hf-467-4be2be95"
TOKEN = "amd-oneclick"

import urllib.request

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
HDRS = {"Authorization": "token " + TOKEN, "Content-Type": "application/json"}


def api(method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, headers=HDRS, method=method, data=data)
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
        txt = r.read().decode("utf-8")
        return json.loads(txt) if txt else {}


code = open(sys.argv[1], encoding="utf-8").read()

# ใช้ kernel เดิมถ้ายังอยู่ ไม่งั้นเปิดใหม่
kernels = api("GET", "/api/kernels")
kid = kernels[0]["id"] if kernels else api("POST", "/api/kernels", {"name": "python3"})["id"]

ws = websocket.create_connection(
    BASE.replace("https://", "wss://") + f"/api/kernels/{kid}/channels?token={TOKEN}",
    sslopt={"cert_reqs": ssl.CERT_NONE}, timeout=120)

msg_id = uuid.uuid4().hex
ws.send(json.dumps({
    "header": {"msg_id": msg_id, "username": "claude", "session": uuid.uuid4().hex,
               "msg_type": "execute_request", "version": "5.3", "date": ""},
    "parent_header": {}, "metadata": {},
    "content": {"code": code, "silent": False, "store_history": False,
                "user_expressions": {}, "allow_stdin": False, "stop_on_error": True},
    "channel": "shell",
}))

deadline = time.time() + 300
while time.time() < deadline:
    m = json.loads(ws.recv())
    t = m.get("msg_type", "")
    if t == "stream":
        print(m["content"]["text"], end="")
    elif t == "error":
        print("REMOTE ERROR:\n" + "\n".join(m["content"].get("traceback", [])))
        break
    elif t == "execute_reply" and m.get("parent_header", {}).get("msg_id") == msg_id:
        break
ws.close()
