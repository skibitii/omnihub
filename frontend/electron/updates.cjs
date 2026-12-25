// New versions come from the releases page on GitHub. The interface decides when: on a click, or by itself while nobody is at the PC (src/update.ts).
const path = require("node:path");
const { autoUpdater } = require("electron-updater");

autoUpdater.autoDownload = false;
autoUpdater.autoInstallOnAppQuit = false;
autoUpdater.logger = null;
autoUpdater.on("error", () => {}); // every failure also comes back from the calls below

const plain = (html) => String(html || "").replace(/<li[^>]*>/gi, "- ").replace(/<br\s*\/?>|<\/(p|li|h\d|ul|ol)>/gi, "\n").replace(/<[^>]+>/g, "")
  .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, "&").replace(/\n\s*\n+/g, "\n").trim().slice(0, 1500);

exports.check = async () => {
  let r;
  try { r = await autoUpdater.checkForUpdates(); }
  catch (e) { if (/No published versions/i.test(String(e?.message))) return null; throw e; }
  return r?.isUpdateAvailable ? { version: r.updateInfo.version, notes: plain(r.updateInfo.releaseNotes) } : null;
};

/** Downloads the version found last. Its checksum is compared before it counts as downloaded. */
exports.get = async (progress) => {
  const tell = (p) => progress(p.percent / 100);
  autoUpdater.on("download-progress", tell);
  try { await autoUpdater.downloadUpdate(); } finally { autoUpdater.removeListener("download-progress", tell); }
};

let held = false, setup = "";
autoUpdater.on("update-downloaded", (e) => { setup = path.basename(e.downloadedFile); });
/** Fetched ahead of time. From then on it is also put in place when OmniHub is closed (main.cjs). */
exports.hold = async (on) => {
  held = on;
  if (on) await autoUpdater.downloadUpdate();
};
exports.waiting = () => held && !!setup;
exports.setup = () => setup;

/** Replaces this version and opens the new one. False if the installer could not be started. */
exports.install = () => { autoUpdater.quitAndInstall(true, true); return autoUpdater.quitAndInstallCalled; };
