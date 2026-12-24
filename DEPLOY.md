# Imposter Game — Online Deployment Guide

Your backend (`app.py`) is built with **FastAPI + WebSockets + SQLite** so multiple mobile phones can play together in real time from anywhere in the world.

---

## 1. Run Locally (Test with Phones on Same Wi-Fi)

```bash
pip install -r requirements.txt
python server.py
```

It prints two URLs:
- **PC Browser:** `http://127.0.0.1:8765/`
- **Mobile Emulator:** `http://127.0.0.1:8765/mobile_preview.html`
- **Phones on same Wi-Fi:** `http://<YOUR-LAN-IP>:8765/`
- **Health Check:** `http://127.0.0.1:8765/health`

*(If a phone on Wi-Fi cannot connect, allow TCP port `8765` in Windows Firewall.)*

---

## 2. Deploy Online Globally (Free / Easiest: Render)

1. Create a GitHub repository and push this folder (`app.py`, `server.py`, `imposter_game.html`, `impostor_game_words.xlsx`, `requirements.txt`, `Procfile`, `Dockerfile`, `render.yaml`, `.gitignore`).
2. Go to **https://render.com** and sign in with GitHub.
3. Click **New + → Blueprint** (or **Web Service**) and select your repository.
   - Render automatically reads `render.yaml`.
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `uvicorn app:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'`
   - Health Check Path: `/health`
4. Click **Deploy**. After 1–2 minutes you get a public HTTPS URL like:
   `https://imposter-game-xxxx.onrender.com`
5. Open that link on any phone anywhere in the world! WebSockets automatically upgrade to `wss://`.

*(You can also deploy the exact same repo to **Railway** or any VPS/Docker host using the included `Dockerfile` and `Procfile`.)*

---

## 3. Environment Variables (Optional)

| Variable | Default | Description |
|---|---|---|
| `PORT` | `8765` (local) / `$PORT` (cloud) | HTTP & WebSocket port |
| `IMPOSTER_DB_PATH` | `./data/imposter.db` | SQLite file path for active rooms |
| `IMPOSTER_WORDS_PATH` | `./impostor_game_words.xlsx` | Excel word bank file path |
| `ALLOWED_ORIGINS` | `*` | Comma-separated CORS origins |
| `MAX_PLAYERS_PER_ROOM` | `20` | Max players allowed per room |
| `WS_DISCONNECT_GRACE_SEC` | `4.0` | Seconds before an abrupt WebSocket drop marks a player Disconnected |
