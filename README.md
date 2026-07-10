# 🚔 Smart AI Police Dispatcher

AI-powered 191 emergency call center for Thailand — built for **AMD Developer Hackathon: ACT II** (Track 3: Unicorn / Public Safety).

A caller presses one button on their phone. The system captures **live voice + real GPS**, transcribes Thai speech in near real-time, lets an LLM triage the incident (type, urgency, location, recommended units), and streams everything to a police dispatcher dashboard with a live map.

## Demo flow

1. Citizen opens `/caller` → taps the red **"โทร 191"** button → grants mic + location
2. Audio is streamed in 4-second chunks over WebSocket
3. Server transcribes each chunk (Whisper) and sends the accumulated transcript to **DeepSeek V4 (via Fireworks AI)** for incident triage
4. Every dispatcher watching `/dashboard` sees: incoming call card, GPS pin on the map, live transcript, and an auto-filled incident form — color-coded by urgency

## Architecture

```
 Citizen browser                    FastAPI server (:8000)                Dispatcher browsers
 ┌──────────────┐   WebSocket    ┌──────────────────────────┐   WebSocket   ┌──────────────┐
 │ caller.html  │ ─────────────▶ │  main.py (hub, in-memory) │ ────────────▶ │dashboard.html│
 │ mic + GPS    │  audio chunks  │       │                   │   broadcast   │ Leaflet map  │
 └──────────────┘                │       ▼                   │               └──────────────┘
                                 │  stt.py ──────────────────┼──▶ remote: Whisper large-v3
                                 │   │  local: faster-whisper│    on AMD MI300X GPU (ROCm)
                                 │   │  small (CPU, in-box)  │    via Cloudflare tunnel
                                 │   ▼                       │    (auto-fallback to local)
                                 │  fireworks_triage.py ─────┼──▶ DeepSeek V4 via Fireworks AI
                                 └──────────────────────────┘    (mock mode without key)
```

- **No database, no framework front-end** — plain HTML/JS, all state in memory. Built to demo.
- **Two-tier speech-to-text**: Whisper `large-v3` running on an **AMD Instinct MI300X** (AMD Developer Cloud) for accuracy, with automatic fallback to a local `small` model baked into the Docker image — a dropped cloud connection never kills a call.

## Quick start (Docker)

```bash
docker build -t smart-dispatcher .
docker run --rm -p 8000:8000 smart-dispatcher
```

Open <http://localhost:8000/caller> and <http://localhost:8000/dashboard> in separate tabs. That's it — the Whisper `small` model is pre-baked into the image, so speech-to-text works offline out of the box.

### Configuration (env vars)

| Variable | Default | Purpose |
|---|---|---|
| `STT_BACKEND` | `local` | `local` = faster-whisper small (CPU) · `remote` = Whisper large-v3 on AMD GPU · `mock` = canned transcript |
| `REMOTE_STT_URL` | — | Public URL of the remote STT server (see below) |
| `FIREWORKS_API_KEY` | — | Enables real LLM incident analysis (mock triage without it) |
| `WHISPER_MODEL` | `small` | Local model size |

### Run STT on an AMD MI300X GPU

On an AMD Developer Cloud Jupyter instance:

```bash
python remote_stt_notebook.py
```

The script loads `openai/whisper-large-v3` onto the GPU, exposes a `/transcribe` endpoint, opens a free Cloudflare tunnel, and prints a public URL. Then run the app with:

```bash
docker run --rm -p 8000:8000 -e STT_BACKEND=remote -e REMOTE_STT_URL=https://<your-tunnel>.trycloudflare.com smart-dispatcher
```

## Run without Docker (dev)

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

## Tech stack

Python 3.12 · FastAPI + WebSocket · faster-whisper / Whisper large-v3 (ROCm on MI300X) · DeepSeek V4 via Fireworks AI · Leaflet + OpenStreetMap · vanilla JS · Docker
