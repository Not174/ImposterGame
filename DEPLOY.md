# Imposter Game — Online Deployment Guide

Your backend (`app.py`) uses **FastAPI + WebSockets + in-memory (RAM) room storage** so multiple mobile devices can play together in real time from anywhere in the world. No external database, Redis, Firebase, or persistent disk is needed.

---

## 1. Run Locally (Test with Phones on Same Wi-Fi)

```bash
pip install -r requirements.txt
python server.py
```

- **PC Browser:** `http://127.0.0.1:8765/`
- **Mobile Emulator:** `http://127.0.0.1:8765/mobile_preview.html`
- **Phones on same Wi-Fi:** `http://<YOUR-LAN-IP>:8765/`
- **Health Check:** `http://127.0.0.1:8765/health`

---

## 2. Deploy Online Globally on Render (Single Instance)

1. Push this repository to GitHub (`https://github.com/Not174/ImposterGame`).
2. Go to **https://render.com** and sign in with GitHub.
3. Click **New + → Blueprint** (or **Web Service**) and select **`Not174/ImposterGame`**.
   - Render automatically reads `render.yaml` (`numInstances: 1`, `healthCheckPath: /health`).
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `uvicorn app:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'`
4. Click **Deploy** and wait 1–2 minutes for your public HTTPS URL (e.g. `https://imposter-game-xxxx.onrender.com`).

> **Important:** Run **1 instance only**, because active rooms and WebSocket connections are stored temporarily in RAM.

---

## 3. Configure the Android APK Backend URL

1. In GitHub repo → **Settings → Secrets and variables → Actions → New repository secret**:
   - Name: `BACKEND_URL`
   - Value: your live HTTPS Render URL (e.g. `https://imposter-game-xxxx.onrender.com`, no trailing slash)
2. Go to **Actions → Build Android APK → Run workflow** (or push to `main`).
3. Download **`ImposterGame-APK`** from **Artifacts** → unzip → install `ImposterGame.apk`.

*(You can also override the URL at build time via `BACKEND_URL` workflow input, or by editing `DEFAULT_BACKEND_URL` inside `www/config.js`.)*

---

## 4. Environment Variables

| Variable | Default | Description |
|---|---|---|
| `PORT` | `8765` (local) / `$PORT` (cloud) | HTTP & WebSocket port |
| `ALLOWED_ORIGINS` | Capacitor + local + `*.onrender.com` | Optional comma-separated extra CORS origins |
| `ROOM_TTL_SECONDS` | `7200` (2h) | Idle timeout before abandoned rooms are removed from RAM |
| `RECONNECT_TIMEOUT_SECONDS` | `1800` (30m) | Seconds a disconnected player's identity/color/score is retained |
| `MAX_PLAYERS_PER_ROOM` | `20` | Max players allowed per room |
| `WS_DISCONNECT_GRACE_SEC` | `4.0` | Seconds before an abrupt WebSocket drop marks a player Disconnected |
| `IMPOSTER_WORDS_PATH` | `./impostor_game_words.xlsx` | Excel word bank file path |
