# Imposter Game — Mobile App Guide (Capacitor: Android & iOS)

Both native project structures are ready (`android/` and `ios/`). Your original game and backend files (`imposter_game.html`, `app.py`, `server.py`, `impostor_game_words.xlsx`) remain untouched.

## Download the Android APK from GitHub Actions

1. Push this repo to GitHub under the name **`ImposterGame`**.
2. *(Recommended for online multiplayer)* In GitHub repo **Settings → Secrets and variables → Actions → New repository secret**, add:
   - Name: `BACKEND_URL`
   - Value: your live FastAPI backend URL (e.g. `https://imposter-game-xxxx.onrender.com`)
   - *(You can also type it manually when clicking **Run workflow** in the Actions tab.)*
3. Open the **Actions** tab → **Build Android APK**.
4. Wait for the green checkmark (~2–4 minutes).
5. Scroll to **Artifacts** and download **`ImposterGame-APK`** → unzip to get **`ImposterGame.apk`**, then install it on your Android phone!

## Local Sync Command (whenever you edit `imposter_game.html`)

```bash
npm run sync
```

This copies `imposter_game.html` → `www/index.html`, injects `www/config.js` (runtime backend URL bridge for `/api/...` and `/ws/...`), and syncs both `android/` and `ios/`.

## iOS Build Note

The Xcode project structure is already generated inside `ios/App/`. Because Apple requires macOS + Xcode to compile and sign `.ipa` files, open `ios/App/App.xcworkspace` on a Mac (after running `pod install` inside `ios/App/`) or use a macOS cloud runner (Codemagic / GitHub Actions `macos-latest`).
