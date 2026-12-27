const { contextBridge, ipcRenderer } = require("electron");
const { url, token } = ipcRenderer.sendSync("omni:connection");
const send = (name) => (...args) => ipcRenderer.send("omni:" + name, ...args);
const ask = (name) => (...args) => ipcRenderer.invoke("omni:" + name, ...args);
if (token) contextBridge.exposeInMainWorld("omni", {
  desktop: true, url, token,
  pickFolder: ask("pickFolder"), pickFile: ask("pickFile"), hotkeys: ask("hotkeys"),
  reveal: send("reveal"), overlay: send("overlay"), focusMain: send("focusMain"), reloadHotkeys: send("reloadHotkeys"),
  overlaySize: send("overlaySize"), clickThrough: send("clickThrough"), computer: send("computer"), sent: send("sent"), hush: send("hush"), background: send("background"), awake: send("awake"), notice: send("notice"), shown: () => ipcRenderer.invoke("omni:shown"), stage: send("stage"), restart: send("restart"), update: ask("update"),
  away: ask("away"),
  onUpdate: (fn) => { ipcRenderer.removeAllListeners("omni:update"); ipcRenderer.on("omni:update", (_, v) => fn(v)); },
  onShown: (fn) => { ipcRenderer.removeAllListeners("omni:shown"); ipcRenderer.on("omni:shown", (_, v) => fn(v)); },
  onHush: (fn) => { ipcRenderer.removeAllListeners("omni:hush"); ipcRenderer.on("omni:hush", (_, v) => fn(v)); },
  onPointer: (fn) => { ipcRenderer.removeAllListeners("omni:pointer"); ipcRenderer.on("omni:pointer", (_, x, y) => fn(x, y)); },
  onOverlayFocus: (fn) => { ipcRenderer.removeAllListeners("omni:focus"); ipcRenderer.on("omni:focus", () => fn()); },
});
