# HAP Avatar shell (Electron)

Always-on-top **frameless** desktop window (no title bar, no menu): shows only the **floating humanoid** on a transparent background.

## Move & close

- **Move the window:** drag the **glow / padding** around the robot (the outer ring). The robot face is for **tap-to-speak**, not dragging.
- **Close:** use **Alt+F4** while the window is focused, or close it from the taskbar.

## Voice in Electron

Electron **does not** expose Chrome’s **Web Speech** dictation API, so the web UI used to show **“Voice n/a”** with a muted icon. The frontend now **falls back automatically** to **server STT** (`VITE_VOICE_PROVIDER=browser` still picks server when Web Speech is missing) using the microphone and `/api/voice/ws/stt`. That path needs **voice-service** running behind the API gateway. The default **`docker-compose.yml`** in this repo does **not** start **voice-service**; run it separately (or add it back to compose) if you rely on server STT in Electron.

This shell also **auto-approves** Electron `media` / `microphone` permission requests so `getUserMedia` is not silently denied.

## Prerequisites

1. **Frontend running** — Vite dev server on port **8080** (e.g. Docker `hap-frontend` published as `localhost:8080`, or `npm run dev` in `frontend/`).
2. **API reachable** — Same as when using the site in the browser (`VITE_API_BASE_URL` / default `http://localhost:8000`), so voice + agent calls work.

## Install & run

```bash
cd desktop/hap-avatar-shell
npm install
npm start
```

This opens a small window that stays **above other windows** (`alwaysOnTop`). You can switch apps or tabs; the avatar window remains on top until you close it.

## Custom URL

```bash
# Production build served elsewhere
set HAP_WIDGET_URL=http://localhost:4173/avatar-widget
npm start
```

(On PowerShell use `$env:HAP_WIDGET_URL="..."` then `npm start`.)

## Limitations

- This is still **web tech inside Electron**: it loads your React route `/avatar-widget`; it does not run native code beside Electron’s shell.
- **Microphone / WebRTC** may prompt for permission inside the Electron window the first time.
- Chromium may still log **`chunked_data_pipe_upload_data_stream … Error: -2`** to the terminal during dev; it is often **benign noise** from the network/media stack. If voice actually fails, confirm `setPermissionCheckHandler` + `setPermissionRequestHandler` are present in `main.js` and that **voice-service** is running (not included in the default compose file).
