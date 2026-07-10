# jupyter_poll.py — คอยอ่าน stt_server.log บน cloud จนเจอ URL trycloudflare
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.request

BASE = "https://radeon-global.anruicloud.com/instances/hf-467-4be2be95"
TOKEN = "amd-oneclick"
HDRS = {"Authorization": "token " + TOKEN}
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def read_log():
    req = urllib.request.Request(
        BASE + "/api/contents/stt_server.log?type=file&format=text&content=1",
        headers=HDRS)
    with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
        return json.loads(r.read().decode("utf-8")).get("content") or ""


last_len = 0
for i in range(90):  # เช็คทุก 10 วิ นานสุด 15 นาที
    try:
        log = read_log()
    except Exception as e:
        print(f"[{i}] อ่าน log ไม่ได้: {e}")
        time.sleep(10)
        continue

    # พิมพ์เฉพาะส่วนใหม่ของ log ให้เห็นความคืบหน้า
    if len(log) > last_len:
        new = log[last_len:]
        for line in new.strip().splitlines():
            if line.strip():
                print("cloud:", line.strip()[:150])
        last_len = len(log)

    m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", log)
    if m:
        print("FOUND_URL:", m.group(0))
        sys.exit(0)
    time.sleep(10)

print("TIMEOUT: ยังไม่เจอ URL ใน 15 นาที")
sys.exit(1)
