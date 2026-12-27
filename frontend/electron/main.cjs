// The desktop shell: starts the engine, shows the main window, Omni Agent's box and the layer it draws on, and owns the global shortcuts.
const { app, BrowserWindow, dialog, globalShortcut, ipcMain, Menu, nativeImage, screen, shell, Tray, powerMonitor, powerSaveBlocker, Notification } = require("electron");
const { spawn, execFile, execFileSync } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const updates = require("./updates.cjs");

const PACKED = app.isPackaged;
const PROJECT = process.env.OMNIHUB_PROJECT || path.resolve(__dirname, "../..");
if (process.env.OMNIHUB_PROFILE) app.setPath("userData", process.env.OMNIHUB_PROFILE);
const DATA = path.join(PACKED || process.env.OMNIHUB_PROFILE ? app.getPath("userData") : PROJECT, "data");
const BAR = { color: "#18191c", symbolColor: "#b9bbc4", height: 50 };

let main, overlay, stage, follow, tray, keep = false, engine, port = 0, token = "", quitting = false, crashes = 0, minimisedForRun = false;
const registered = {};
const base = () => `http://127.0.0.1:${port}`;

if (!app.requestSingleInstanceLock()) app.quit();
else if (early()) app.exit(0);
else app.whenReady().then(start);
app.on("second-instance", () => focusMain());

function freePort(want) {
  return new Promise((ok) => {
    const s = net.createServer();
    s.once("error", () => (want ? ok(freePort(0)) : ok(0)));
    s.listen(want, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); });
  });
}

async function call(method, route, body) {
  return fetch(`${base()}/api${route}`, { method, headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: body && JSON.stringify(body), signal: AbortSignal.timeout(5000) });
}

function command() {
  if (PACKED) return [path.join(process.resourcesPath, "engine", "omnihub-engine.exe"), [], process.resourcesPath];
  const { python } = JSON.parse(fs.readFileSync(path.join(PROJECT, "data", "runtime.json"), "utf8"));
  return [python, ["-m", "omnihub"], path.join(PROJECT, "backend")];
}

async function startEngine() {
  fs.mkdirSync(DATA, { recursive: true });
  port = await freePort(port || 8765); // the same port every time keeps paired phones working
  const [exe, args, cwd] = command();
  const env = { ...process.env, OMNIHUB_DATA: DATA, OMNIHUB_PORT: String(port), OMNIHUB_PARENT_PID: String(process.pid), PYTHONUTF8: "1",
    OMNIHUB_WORKSPACE: process.env.OMNIHUB_WORKSPACE || path.join(app.getPath("documents"), "OmniHub"),
    OMNIHUB_DIST: PACKED ? path.join(process.resourcesPath, "ui") : path.join(__dirname, "../dist") };
  const child = (engine = spawn(exe, args, { cwd, env, windowsHide: true, stdio: ["ignore", "ignore", "pipe"] }));
  let errors = "";
  child.stderr.on("data", (d) => { errors = (errors + d).slice(-4000); });
  child.on("error", (e) => { errors += e.message; });
  child.on("exit", (code) => { child.gone = true; if (!quitting && child.up) engineDied(code, errors); });
  for (let i = 0; i < 600; i++) {
    if (child.gone || child.exitCode !== null) break;
    try {
      const r = await fetch(`${base()}/api/health`, { signal: AbortSignal.timeout(1000) });
      if (r.ok) { token = fs.readFileSync(path.join(DATA, "access-token"), "ascii").trim(); child.up = true; return; }
    } catch { /* not listening yet */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  killTree(child.pid);
  throw new Error(errors.trim().split("\n").slice(-6).join("\n") || "The engine did not start.");
}

async function engineDied(code, errors) {
  if (++crashes > 3) return fail(new Error(errors.trim().split("\n").slice(-6).join("\n") || `The engine stopped (code ${code}).`));
  try { await startEngine(); await register(); load(main); load(overlay, "overlay"); load(stage, "stage"); } catch (e) { fail(e); }
}

function fail(e) {
  dialog.showErrorBox("OmniHub could not start", `${e.message}\n\nThe full log is in ${path.join(DATA, "omnihub.log")}`);
  quitting = true;
  app.quit();
}

function killTree(pid) { if (pid) execFile("taskkill", ["/pid", String(pid), "/T", "/F"], { windowsHide: true }, () => {}); }

function guard(win) {
  win.webContents.setWindowOpenHandler(({ url }) => { if (/^https?:\/\//.test(url)) shell.openExternal(url); return { action: "deny" }; });
  win.webContents.on("will-navigate", (e, url) => { if (!port || new URL(url).origin !== base()) e.preventDefault(); });
  const page = (d) => !!port && (d.requestingUrl || d.securityOrigin || "").startsWith(base() + "/"); // not the apps people try out inside OmniHub
  win.webContents.session.setPermissionRequestHandler((_, name, done, d) => done(name === "clipboard-sanitized-write" || (name === "media" && page(d) && !(d.mediaTypes || []).includes("video"))));
}
const web = () => ({ preload: path.join(__dirname, "preload.cjs"), contextIsolation: true, sandbox: true, nodeIntegration: false, backgroundThrottling: false, spellcheck: false, autoplayPolicy: "no-user-gesture-required" });
const load = (win, part) => win && !win.isDestroyed() && win.loadURL(`${base()}/${part ? `?${part}=1` : ""}`);

function boundsFile() { return path.join(app.getPath("userData"), "window.json"); }
function savedBounds() {
  try {
    const b = JSON.parse(fs.readFileSync(boundsFile(), "utf8"));
    const a = screen.getDisplayMatching(b).workArea;
    if (b.x < a.x + a.width - 80 && b.x + b.width > a.x + 80 && b.y >= a.y - 8 && b.y < a.y + a.height - 80) return b;
  } catch { /* first start */ }
  const a = screen.getPrimaryDisplay().workAreaSize;
  return { width: Math.min(1360, a.width - 40), height: Math.min(880, a.height - 40) };
}

/** After an update that came by itself, the window comes back the way it was, and never in front of what the person is doing.
 *  "quit": it was put in place while OmniHub was being closed, so it stays closed. */
function comeBack() { return path.join(app.getPath("userData"), "come-back"); }
function changing() { return path.join(app.getPath("userData"), "updating"); }
/** Opened by hand while the installer still replaces the files: it steps aside, and the installer opens the new version when it is done. */
function early() {
  let setup;
  try { setup = fs.readFileSync(changing(), "utf8"); fs.unlinkSync(changing()); } catch { return false; }
  if (!setup || process.argv.includes("--updated")) return false;
  try {
    if (!execFileSync("tasklist", ["/fi", `imagename eq ${setup}`, "/fo", "csv", "/nh"], { encoding: "utf8", windowsHide: true, timeout: 10000 }).includes(setup)) return false;
    fs.writeFileSync(changing(), setup); // for the next impatient click
    fs.writeFileSync(comeBack(), "");
    return true;
  } catch { return false; }
}
/** `how`: see comeBack. The engine is closed already, because its files are replaced too. */
function change(how) {
  try { fs.writeFileSync(comeBack(), how); fs.writeFileSync(changing(), updates.setup()); } catch { /* then it opens as usual */ }
  if (updates.install()) return;
  for (const f of [comeBack(), changing()]) fs.rmSync(f, { force: true });
  if (how !== "quit") app.relaunch();
  app.quit();
}
function cameBack() { try { const how = fs.readFileSync(comeBack(), "utf8"); fs.unlinkSync(comeBack()); return how; } catch { return ""; } }

async function start() {
  const back = cameBack();
  if (back === "quit") return app.exit(0);
  app.setAppUserModelId("app.omnihub.desktop");
  Menu.setApplicationMenu(PACKED ? null : Menu.getApplicationMenu());
  main = new BrowserWindow({ ...savedBounds(), minWidth: 420, minHeight: 520, show: false, backgroundColor: "#18191c", title: "OmniHub",
    icon: path.join(__dirname, "icon.png"), titleBarStyle: "hidden", titleBarOverlay: BAR, webPreferences: web() });
  guard(main);
  main.once("ready-to-show", () => {
    if (process.argv.includes("--hidden") || back === "hidden") return;
    if (back === "small") main.minimize(); else if (back === "behind") main.showInactive(); else main.show();
  });
  main.on("close", () => { if (!main.isMinimized() && !main.isMaximized()) try { fs.writeFileSync(boundsFile(), JSON.stringify(main.getBounds())); } catch { /* not worth stopping for */ } });
  main.on("close", (e) => { if (keep && !quitting) { e.preventDefault(); main.hide(); } }); // goes on listening, next to the clock
  main.on("closed", () => app.quit());
  main.on("restore", () => { minimisedForRun = false; });
  await main.loadFile(path.join(__dirname, "splash.html"));
  try { await startEngine(); } catch (e) { return fail(e); }
  await load(main);
  makeOverlay();
  makeStage();
  await register();
}

// Omni Agent's box and stage --------------------------------------------
const BOX = 344;
function onTop(options) { // both stay above every window and out of the screenshots agents take
  const w = new BrowserWindow({ show: false, frame: false, transparent: true, resizable: false, maximizable: false, minimizable: false, fullscreenable: false,
    skipTaskbar: true, alwaysOnTop: true, hasShadow: false, webPreferences: web(), ...options });
  w.on("page-title-updated", (e) => e.preventDefault()); // the engine knows these windows by their titles
  w.setAlwaysOnTop(true, "screen-saver");
  w.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  w.setContentProtection(true);
  guard(w);
  return w;
}
function boxPlace() {
  try {
    const p = JSON.parse(fs.readFileSync(path.join(app.getPath("userData"), "box.json"), "utf8"));
    const a = screen.getDisplayNearestPoint(p).workArea;
    if (p.x >= a.x - 40 && p.x < a.x + a.width - 100 && p.y >= a.y && p.y < a.y + a.height - 60) return { x: p.x, y: p.y };
  } catch { /* not moved yet */ }
  const a = screen.getPrimaryDisplay().workArea;
  return { x: a.x + Math.round((a.width - BOX) / 2), y: a.y };
}
function makeOverlay() {
  overlay = onTop({ width: BOX, height: 80, ...boxPlace(), title: "OmniHub box" });
  overlay.on("moved", () => { const { x, y } = overlay.getBounds(); try { fs.writeFileSync(path.join(app.getPath("userData"), "box.json"), JSON.stringify({ x, y })); } catch { /* not worth stopping for */ } });
  for (const [ev, seen] of [["show", true], ["hide", false]]) overlay.on(ev, () => overlay?.webContents.send("omni:shown", seen));
  overlay.on("closed", () => { overlay = null; });
  return load(overlay, "overlay");
}
function makeStage() {
  stage = onTop({ ...area(), focusable: false, title: "OmniHub stage" });
  stage.setIgnoreMouseEvents(true);
  stage.on("closed", () => { stage = null; });
  return load(stage, "stage");
}
/** One pixel short, because Windows treats a window that covers a whole screen as a full-screen game. */
function area(rect) {
  const b = rect && rect[2] ? screen.screenToDipRect(null, { x: rect[0], y: rect[1], width: rect[2], height: rect[3] }) : screen.getPrimaryDisplay().bounds;
  return { x: b.x, y: b.y, width: b.width, height: b.height - 1 };
}
function showOverlay(focus) {
  if (!overlay) return;
  if (focus) { overlay.show(); overlay.focus(); overlay.webContents.send("omni:focus"); } else overlay.showInactive();
  overlay.setAlwaysOnTop(true, "screen-saver");
}
function focusMain() { if (!main) return; if (main.isMinimized()) main.restore(); main.show(); main.focus(); }

// shortcuts -------------------------------------------------------------
const NAMES = { ctrl: "Control", control: "Control", win: "Super", esc: "Escape", pageup: "PageUp", pagedown: "PageDown" };
const accelerator = (s) => s.split("+").map((k) => k.trim()).filter(Boolean).map((k) => NAMES[k.toLowerCase()] || k[0].toUpperCase() + k.slice(1)).join("+");
async function register() {
  globalShortcut.unregisterAll();
  for (const k of Object.keys(registered)) delete registered[k];
  const { settings } = await (await call("GET", "/state")).json();
  const add = (keys, fn) => { try { registered[keys] = globalShortcut.register(accelerator(keys), fn); } catch { registered[keys] = false; } };
  add(settings.computer.overlay_hotkey, () => (overlay?.isVisible() ? overlay.hide() : showOverlay(true)));
  for (const k of settings.computer.kill_hotkeys) add(k, () => call("POST", "/kill").catch(() => {}));
}

// requests from the interface --------------------------------------------
const ours = (e) => [main, overlay, stage].some((w) => w && !w.isDestroyed() && w.webContents === e.sender) && e.senderFrame === e.sender.mainFrame && e.senderFrame.url.startsWith(base() + "/");
const on = (name, fn) => ipcMain.on("omni:" + name, (e, ...a) => { if (ours(e)) fn(...a); });
const handle = (name, fn) => ipcMain.handle("omni:" + name, (e, ...a) => { if (!ours(e)) throw new Error("Not allowed"); return fn(...a); });
ipcMain.on("omni:connection", (e) => { e.returnValue = port && token && ours(e) ? { url: base(), token } : { url: "", token: "" }; });
handle("pickFolder", async () => (await dialog.showOpenDialog(main, { properties: ["openDirectory", "createDirectory"] })).filePaths[0] ?? null);
handle("pickFile", async () => (await dialog.showOpenDialog(main, { properties: ["openFile"], filters: [{ name: "GGUF models", extensions: ["gguf"] }] })).filePaths[0] ?? null);
handle("hotkeys", () => ({ ...registered }));
on("reveal", (p) => { if (typeof p === "string" && fs.existsSync(p)) fs.statSync(p).isDirectory() ? shell.openPath(p) : shell.showItemInFolder(p); });
on("overlay", (cmd) => { if (cmd === "peek") { if (!overlay?.isVisible()) showOverlay(false); } else if (cmd === "hide" || (cmd === "toggle" && overlay?.isVisible())) overlay?.hide(); else showOverlay(true); });
on("focusMain", focusMain);
on("reloadHotkeys", () => register().catch(() => {}));
handle("away", () => powerMonitor.getSystemIdleTime()); // seconds since the last key or mouse movement
handle("update", async (what, quiet) => {
  if (what === "check") return updates.check();
  if (what === "hold" || what === "drop") return updates.hold(what === "hold");
  await updates.get((share) => main?.webContents.send("omni:update", Math.min(share, 0.99)));
  main?.webContents.send("omni:update", 1);
  const how = !quiet || !main ? "" : !main.isVisible() ? "hidden" : main.isMinimized() ? "small" : "behind";
  await closeEngine();
  change(how);
});
on("restart", () => { updates.hold(false); app.relaunch(); app.quit(); }); // not while an update replaces its files
on("clickThrough", (v) => overlay?.setIgnoreMouseEvents(!!v));
on("overlaySize", (w, h) => {
  if (!overlay || !(w > 0 && h > 0)) return;
  const b = overlay.getBounds(), a = screen.getDisplayMatching(b).workArea; // in the lower half of the screen it grows upwards
  const height = Math.min(h, a.height), low = b.y + b.height / 2 > a.y + a.height / 2;
  const y = Math.max(a.y, Math.min(low ? b.y + b.height - height : b.y, a.y + a.height - height));
  overlay.setBounds({ x: b.x, y, width: Math.min(w, 800), height });
});
handle("shown", () => !!overlay?.isVisible());
on("hush", (v) => overlay?.webContents.send("omni:hush", !!v)); // somebody is dictating into a chat
on("background", (stay, startup) => {
  keep = !!stay;
  if (keep && !tray) {
    tray = new Tray(nativeImage.createFromPath(path.join(__dirname, "icon.png")).resize({ width: 16, height: 16 }));
    tray.setToolTip("OmniHub is listening for its name");
    tray.setContextMenu(Menu.buildFromTemplate([{ label: "Open OmniHub", click: focusMain }, { label: "Open Omni Agent", click: () => showOverlay(true) }, { type: "separator" }, { label: "Quit", click: () => app.quit() }]));
    tray.on("click", focusMain);
  } else if (!keep && tray) { tray.destroy(); tray = null; if (main && !main.isVisible()) main.show(); }
  if (PACKED) app.setLoginItemSettings({ openAtLogin: !!startup, args: ["--hidden"] });
});
let awake = 0, awakeFor = "";
on("awake", (how) => { // the PC does not fall asleep in the middle of a long job
  if (how === awakeFor) return;
  if (awakeFor) powerSaveBlocker.stop(awake);
  awakeFor = how === "pc" || how === "screen" ? how : "";
  if (awakeFor) awake = powerSaveBlocker.start(how === "screen" ? "prevent-display-sleep" : "prevent-app-suspension");
});
const notes = new Set(); // kept until they are gone, otherwise a click on them is lost
on("notice", (title, text) => {
  if (!main || main.isFocused() || !Notification.isSupported()) return;
  const n = new Notification({ title: String(title).slice(0, 80), body: String(text).slice(0, 200), silent: true, icon: path.join(__dirname, "icon.png") });
  notes.add(n);
  n.on("click", focusMain);
  for (const e of ["click", "close", "failed"]) n.on(e, () => notes.delete(n));
  n.show();
});
on("sent", () => overlay?.blur()); // hands the keyboard back to the app underneath
on("computer", (active, agent, rect) => { // the main window steps aside while an agent uses the screen
  if (active) {
    stage?.setBounds(area(rect));
    showOverlay(false);
    if (main && !main.isMinimized()) { minimisedForRun = !agent; main.minimize(); }
  } else {
    overlay?.setIgnoreMouseEvents(false);
    if (minimisedForRun) { minimisedForRun = false; overlay?.hide(); main?.restore(); } // Omni Agent's answer stays in its box
  }
});
on("stage", (show, pointer) => {
  if (!stage) return;
  clearInterval(follow);
  if (!show) return stage.hide();
  if (!stage.isVisible()) { stage.showInactive(); stage.setAlwaysOnTop(true, "screen-saver"); overlay?.moveTop(); }
  let last = "";
  if (pointer) follow = setInterval(() => {
    if (!stage || stage.isDestroyed()) return clearInterval(follow);
    const p = screen.getCursorScreenPoint(), b = stage.getBounds(), at = `${p.x},${p.y}`;
    if (at !== last) { last = at; stage.webContents.send("omni:pointer", p.x - b.x, p.y - b.y); }
  }, 16);
});

app.on("window-all-closed", () => app.quit());
async function closeEngine() {
  quitting = true;
  globalShortcut.unregisterAll();
  if (!engine || engine.gone) return;
  for (const w of [overlay, stage]) if (w && !w.isDestroyed()) w.hide();
  const gone = new Promise((r) => engine.once("exit", r));
  await call("POST", "/shutdown").catch(() => {});
  await Promise.race([gone, new Promise((r) => setTimeout(r, 12000))]);
  if (!engine.gone) killTree(engine.pid);
}
app.on("before-quit", async (e) => {
  if (quitting) return;
  if (engine && !engine.gone) e.preventDefault(); else return;
  if (main && !main.isDestroyed()) main.hide();
  await closeEngine();
  if (updates.waiting()) change("quit"); else app.quit();
});
