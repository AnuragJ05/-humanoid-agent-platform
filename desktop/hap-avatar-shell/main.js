"use strict";

/**
 * Small Electron shell: loads /avatar-widget from the Vite dev server (or any URL)
 * with always-on-top so the avatar stays visible over other apps while you work.
 *
 * Usage: start the HAP frontend on port 8080, then from this folder run `npm start`.
 * Override URL: set HAP_WIDGET_URL=https://...
 */

const { app, BrowserWindow, shell, session, Menu } = require("electron");

const DEFAULT_URL = "http://localhost:8080/avatar-widget";

/** Allow mic for typical dev URLs (loopback + LAN). */
function isTrustedMediaOrigin(requestingOrigin) {
  try {
    const { hostname } = new URL(requestingOrigin || "http://localhost/");
    const h = hostname.toLowerCase();
    if (h === "localhost" || h === "127.0.0.1" || h === "[::1]" || h === "0.0.0.0") return true;
    if (h.endsWith(".local")) return true;
    if (/^192\.168\.\d{1,3}\.\d{1,3}$/.test(h)) return true;
    if (/^10\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(h)) return true;
    const m = /^172\.(\d{1,3})\./.exec(h);
    if (m) {
      const second = Number.parseInt(m[1], 10);
      if (second >= 16 && second <= 31) return true;
    }
    return false;
  } catch {
    return false;
  }
}

function setupMediaPermissions() {
  // Both handlers are required for reliable media access in Electron.
  session.defaultSession.setPermissionCheckHandler((_wc, permission, requestingOrigin) => {
    if (permission === "media" || permission === "microphone") {
      return isTrustedMediaOrigin(requestingOrigin);
    }
    return undefined;
  });
  session.defaultSession.setPermissionRequestHandler((_wc, permission, callback) => {
    if (permission === "media" || permission === "microphone") {
      callback(true);
      return;
    }
    callback(false);
  });
}

function createWindow() {
  const win = new BrowserWindow({
    width: 300,
    height: 340,
    minWidth: 220,
    minHeight: 260,
    alwaysOnTop: true,
    show: false,
    title: "HumynX",
    frame: false,
    transparent: true,
    hasShadow: true,
    resizable: true,
    maximizable: false,
    fullscreenable: false,
    backgroundColor: "#00000000",
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
    },
  });

  const url = process.env.HAP_WIDGET_URL || DEFAULT_URL;
  win.loadURL(url);
  win.once("ready-to-show", () => win.show());

  win.webContents.setWindowOpenHandler(({ url: target }) => {
    shell.openExternal(target);
    return { action: "deny" };
  });
}

app.whenReady().then(() => {
  Menu.setApplicationMenu(null);
  setupMediaPermissions();
  createWindow();
});

app.on("window-all-closed", () => {
  app.quit();
});
