"use strict";
/**
 * 模型雷达 · 桌面版
 *
 * 结构：主进程起一个只监听 127.0.0.1 的小 HTTP 服务，窗口加载它。
 * 这样面板里的「刷新」按钮可以 POST /api/refresh，跟浏览器版同一套契约，
 * 但数据管道是本进程内的 JS（fetcher.js），不再依赖本机 Python。
 */

const { app, BrowserWindow, globalShortcut, Tray, Menu, shell, nativeImage } = require("electron");
const http = require("http");
const fs = require("fs");
const path = require("path");
const { fetchAll } = require("./fetcher");

/* 老显卡 / 远程桌面下 GPU 合成容易黑屏，宁可软件渲染 */
app.disableHardwareAcceleration();

const WINDOW_DAYS = 400;          // 数据窗口：面板内部再按 30天/3月/半年/1年 过滤
const HOTKEY_CANDIDATES = ["Control+Alt+M", "Control+Alt+R", "Control+Shift+M", "Control+Alt+N"];
let hotkey = "";
const RES = path.join(__dirname, "resources");

let win = null;
let tray = null;
let server = null;
let port = 0;
let busy = false;
let quitting = false;

/* ---------- 数据文件 ---------- */
const dataFile = () => path.join(app.getPath("userData"), "latest.json");
const snapDir = () => path.join(app.getPath("userData"), "snapshots");

function readPayload() {
  const p = dataFile();
  if (!fs.existsSync(p)) {
    /* 首次运行：带上打包时的那份数据，保证打开就有内容 */
    const seed = path.join(RES, "latest.json");
    if (fs.existsSync(seed)) fs.copyFileSync(seed, p);
    else return { generated_at: new Date().toISOString(), days: WINDOW_DAYS, models: [] };
  }
  try {
    return JSON.parse(fs.readFileSync(p, "utf8"));
  } catch {
    return { generated_at: new Date().toISOString(), days: WINDOW_DAYS, models: [] };
  }
}

function writePayload(payload) {
  const p = dataFile();
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, JSON.stringify(payload, null, 1), "utf8");
  try {
    fs.mkdirSync(snapDir(), { recursive: true });
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    fs.writeFileSync(path.join(snapDir(), `snapshot-${stamp}.json`),
      JSON.stringify(payload, null, 1), "utf8");
    /* 只留最近 30 份快照 */
    const files = fs.readdirSync(snapDir()).filter(f => f.startsWith("snapshot-")).sort();
    for (const f of files.slice(0, Math.max(0, files.length - 30))) {
      fs.unlinkSync(path.join(snapDir(), f));
    }
  } catch { /* 快照失败不影响主流程 */ }
}

const templateHtml = () => fs.readFileSync(path.join(RES, "template.html"), "utf8");

/* ---------- HTTP ---------- */
function sendJson(res, obj, code = 200) {
  const body = Buffer.from(JSON.stringify(obj), "utf8");
  res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": body.length });
  res.end(body);
}

function startServer() {
  return new Promise((resolve, reject) => {
    server = http.createServer(async (req, res) => {
      const url = (req.url || "/").split("?")[0];

      if (req.method === "GET" && (url === "/" || url === "/index.html")) {
        const payload = readPayload();
        const html = templateHtml().replace("__DATA__", JSON.stringify(payload));
        const body = Buffer.from(html, "utf8");
        res.writeHead(200, { "Content-Type": "text/html; charset=utf-8", "Content-Length": body.length });
        res.end(body);
        return;
      }

      if (req.method === "GET" && url === "/api/data") {
        sendJson(res, readPayload());
        return;
      }

      if (req.method === "POST" && url === "/api/refresh") {
        if (busy) { sendJson(res, { ok: false, error: "上一次刷新还在进行中" }, 429); return; }
        busy = true;
        const t0 = Date.now();
        try {
          const payload = await fetchAll({
            days: WINDOW_DAYS,
            onWarn: (org, err) => console.warn(`[hf] ${org}: ${err.message}`),
          });
          writePayload(payload);
          console.log(`[refresh] ${payload.models.length} 条，用时 ${((Date.now() - t0) / 1000).toFixed(1)}s`);
          sendJson(res, { ok: true, payload });
        } catch (err) {
          console.error("[refresh] 失败", err);
          sendJson(res, { ok: false, error: err.message || String(err) }, 500);
        } finally {
          busy = false;
        }
        return;
      }

      if (url === "/favicon.ico") { res.writeHead(204); res.end(); return; }
      sendJson(res, { ok: false, error: "not found" }, 404);
    });

    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      port = server.address().port;
      resolve(port);
    });
  });
}

/* ---------- 窗口 ---------- */
const boundsFile = () => path.join(app.getPath("userData"), "window.json");

function loadBounds() {
  try {
    const b = JSON.parse(fs.readFileSync(boundsFile(), "utf8"));
    if (b && b.width > 400 && b.height > 300) return b;
  } catch { /* 首次运行 */ }
  return { width: 1400, height: 900 };
}

function saveBounds() {
  if (!win || win.isDestroyed()) return;
  try {
    fs.writeFileSync(boundsFile(), JSON.stringify(win.getNormalBounds()), "utf8");
  } catch { /* 忽略 */ }
}

function createWindow() {
  const b = loadBounds();
  win = new BrowserWindow({
    width: b.width,
    height: b.height,
    x: b.x,
    y: b.y,
    minWidth: 900,
    minHeight: 600,
    backgroundColor: "#0d1117",
    autoHideMenuBar: true,
    show: false,
    title: "模型雷达",
    icon: path.join(RES, "icon.png"),
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      spellcheck: false,
    },
  });

  win.loadURL(`http://127.0.0.1:${port}/`);
  console.log(`[load] http://127.0.0.1:${port}/`);

  /* 加载失败也要把窗口亮出来，否则用户只看到"点了没反应" */
  win.webContents.on("did-fail-load", (_e, code, desc, url) => {
    console.error("[load] 失败", code, desc, url);
    if (!win.isDestroyed()) win.show();
  });
  setTimeout(() => { if (win && !win.isDestroyed() && !win.isVisible()) win.show(); }, 2500);

  win.once("ready-to-show", () => { console.log("[window] ready"); win.show(); });
  win.on("resize", saveBounds);
  win.on("move", saveBounds);

  /* 外链走系统浏览器，不在应用内开新窗口 */
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });

  /* 关窗口 = 退出（没有常驻诉求，不做托盘驻留） */
  win.on("close", () => { quitting = true; saveBounds(); });

  /* F12 开发者工具，方便以后排查 */
  win.webContents.on("before-input-event", (e, input) => {
    if (input.key === "F12" && input.type === "keyDown") win.webContents.toggleDevTools();
    if (input.key === "F5" && input.type === "keyDown") win.reload();
  });
}

function toggleWindow() {
  if (!win || win.isDestroyed()) return;
  if (win.isVisible() && win.isFocused()) win.hide();
  else { win.show(); win.focus(); }
}

async function refreshInBackground() {
  if (busy) return;
  busy = true;
  try {
    console.log("[refresh] 托盘触发");
    const payload = await fetchAll({ days: WINDOW_DAYS });
    writePayload(payload);
    if (win && !win.isDestroyed()) win.reload();
  } catch (err) {
    console.error("[refresh] 失败", err);
  } finally {
    busy = false;
  }
}

/* ---------- 生命周期 ---------- */
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (win) { if (!win.isVisible()) win.show(); win.focus(); }
  });

  app.whenReady().then(async () => {
    try {
      await startServer();
    } catch (err) {
      console.error("本地服务启动失败", err);
      app.quit();
      return;
    }
    createWindow();

    for (const combo of HOTKEY_CANDIDATES) {
      if (globalShortcut.register(combo, toggleWindow)) { hotkey = combo; break; }
    }
    console.log(`[hotkey] ${hotkey || "全部被占用，快捷键不可用"}`);

    /* 托盘：有图标就挂一个，方便不显示窗口时唤出 */
    const iconPath = path.join(RES, "icon.png");
    if (fs.existsSync(iconPath)) {
      try {
        tray = new Tray(nativeImage.createFromPath(iconPath));
        tray.setToolTip("模型雷达");
        tray.setContextMenu(Menu.buildFromTemplate([
          { label: hotkey ? `唤出（${hotkey}）` : "唤出", click: toggleWindow },
          { label: "刷新数据", click: refreshInBackground },
          { type: "separator" },
          { label: "退出", click: () => { quitting = true; app.quit(); } },
        ]));
        tray.on("click", toggleWindow);
      } catch (err) { console.warn("托盘创建失败", err.message); }
    }
  });

  app.on("window-all-closed", () => app.quit());
  app.on("will-quit", () => globalShortcut.unregisterAll());
  app.on("before-quit", () => { quitting = true; if (server) server.close(); });
}
