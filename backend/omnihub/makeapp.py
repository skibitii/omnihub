"""Tries a web app in a real browser without showing it, and turns one into a Windows program."""
from __future__ import annotations

import base64
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from mimetypes import guess_type
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from PIL import Image

from . import apk
from .providers.cli import NO_WINDOW

SIZES = {"phone": (412, 915), "tablet": (900, 1180), "laptop": (1366, 860)}
TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm", ".webmanifest": "application/json", ".svg": "image/svg+xml"}

WATCH = """<script>(()=>{const log=[],add=(k,t)=>log.length<60&&log.push(k+": "+String(t).slice(0,600));
addEventListener("error",e=>add("error",e.message?`${e.message} (${(e.filename||"").split("/").pop()}:${e.lineno})`:`could not load ${e.target&&(e.target.src||e.target.href)}`),true);
addEventListener("unhandledrejection",e=>add("error",e.reason&&(e.reason.stack||e.reason)));
for(const k of["error","warn","log"]){const f=console[k];console[k]=(...a)=>{add("console."+k,a.map(x=>typeof x=="object"?JSON.stringify(x):x).join(" "));f.apply(console,a)}}
addEventListener("load",()=>setTimeout(async()=>{let result;try{result=await(async()=>{/*SCRIPT*/})()}catch(e){add("error","your script: "+(e.stack||e))}
const d=document.documentElement;await new Promise(r=>setTimeout(r,300));
(/*SEND*/)({log,result:result===undefined?null:result,title:document.title,text:document.body.innerText.slice(0,4000),sideways:d.scrollWidth>innerWidth+1})},400))})()</script>"""


# Hidden, on its own, and never signed in to anything: Edge would otherwise use the Windows account by itself.
HIDDEN = ["--headless=new", "--disable-gpu", "--no-first-run", "--disable-sync", "--incognito", "--inprivate"]


def browser() -> str | None:
    if os.name != "nt":
        import shutil
        return next((p for n in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge") if (p := shutil.which(n))), None)
    roots = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    return next((str(p) for tail in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe") for r in roots if r and (p := Path(r, tail)).is_file()), None)


def try_page(folder: Path, size: str, script: str) -> tuple[dict[str, Any], bytes]:
    """Opens the app in a hidden browser with an empty profile. Returns what the page reported, and a picture."""
    exe = browser()
    if not exe:
        raise RuntimeError("Trying the app needs Microsoft Edge or Google Chrome, and neither is installed.")
    apk.web_files(folder)
    root, report, ready = folder.resolve(), {}, threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def do_POST(self) -> None:
            report.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            ready.set()
            self.send_response(204)
            self.end_headers()

        def do_GET(self) -> None:
            name = unquote(urlsplit(self.path).path).lstrip("/") or "index.html"
            if name == "__wait":  # the picture is taken once everything has loaded, and this loads when the app has reported
                ready.wait(15)
                self.send_response(204)
                self.end_headers()
                return
            if name == "__frame":  # a phone is narrower than the narrowest browser window
                data = f'<!doctype html><style>html,body{{margin:0;overflow:hidden}}</style><iframe src="/" style="border:0;display:block;width:{w}px;height:{h}px"></iframe><img src="/__wait" hidden>'.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            p = (root / name).resolve()
            if name == "favicon.ico" or not p.is_relative_to(root) or not p.is_file():
                self.send_response(204 if name == "favicon.ico" else 404)
                self.end_headers()
                return
            data = p.read_bytes()
            if name == "index.html":
                page = data.decode("utf-8", "replace")
                watch = WATCH.replace("/*SEND*/", 'r=>fetch("/__report",{method:"POST",body:JSON.stringify(r)})').replace("/*SCRIPT*/", script.replace("</script", "<\\/script"))
                at = re.search(r"<head[^>]*>", page, re.I)
                data = (page[:at.end()] + watch + page[at.end():] if at else watch + page).encode()
            self.send_response(200)
            self.send_header("Content-Type", TYPES.get(p.suffix.lower()) or guess_type(p.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    w, h = SIZES[size]
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="omnihub-try-", ignore_cleanup_errors=True) as tmp:
            shot = Path(tmp, "shot.png")
            subprocess.run([exe, *HIDDEN, "--hide-scrollbars", f"--user-data-dir={tmp}/profile",
                            f"--window-size={max(w, 700)},{h}", f"--screenshot={shot}", f"http://127.0.0.1:{server.server_port}/__frame"],
                           capture_output=True, timeout=60, creationflags=NO_WINDOW)
            ready.wait(1)
            if not shot.is_file():
                raise RuntimeError("The browser could not open the app.")
            out = io.BytesIO()
            Image.open(shot).crop((0, 0, w, h)).save(out, "PNG")
            return report, out.getvalue()
    finally:
        server.shutdown()
        server.server_close()


# Windows program -----------------------------------------------------------
# windows_shell/ has the source of this program: a window that shows the app added to the end of the file.
TEMPLATE = Path(__file__).with_name("template.exe")
NAME_SLOT = "OMNIHUB_APP_NAME".ljust(64, "_").encode("utf-16-le")
MARK = b"OMNIHUB1"
ICONS = (16, 24, 32, 48, 64, 128, 256)

SHORTCUTS = r"""$ErrorActionPreference = 'Stop'; $s = New-Object -ComObject WScript.Shell
foreach ($d in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) { if (!$d -or !(Test-Path $d)) { continue }
  $l = $s.CreateShortcut((Join-Path $d ($env:OMNI_NAME + '.lnk'))); $l.TargetPath = $env:OMNI_EXE; $l.WorkingDirectory = Split-Path $env:OMNI_EXE; $l.Save() }
$k = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\OmniHubApp-' + $env:OMNI_ID; New-Item $k -Force | Out-Null
$v = @{DisplayName=$env:OMNI_NAME; DisplayIcon=$env:OMNI_EXE; Publisher='Made with OmniHub'; InstallLocation=(Split-Path $env:OMNI_EXE); UninstallString='"' + $env:OMNI_EXE + '" --uninstall'}
foreach ($n in $v.Keys) { Set-ItemProperty $k $n $v[$n] }; foreach ($n in 'NoModify', 'NoRepair') { Set-ItemProperty $k $n 1 -Type DWord }"""


def build_exe(folder: Path, info: apk.AppInfo, target: Path, size: tuple[int, int] = (1100, 780), pc: bool = False) -> int:
    files = apk.web_files(folder)
    if info.icon is None and (folder / "icon.png").is_file():
        info.icon = folder / "icon.png"
    layers = {k: Image.open(io.BytesIO(v)).convert("RGBA") for k, v in apk.icons(info).items()}
    art = Image.alpha_composite(layers["icon_back"], layers["icon_front"]).crop((54, 54, 378, 378))
    shell = TEMPLATE.read_bytes()
    for s in ICONS:
        png = io.BytesIO()
        art.resize((s, s), Image.Resampling.LANCZOS).save(png, "PNG")
        at = shell.index(b"OMNIHUB_ICON_%03d" % s)
        shell = shell[:at] + png.getvalue().ljust(16, b"\0") + shell[at + len(png.getvalue()):]
    shell = shell.replace(NAME_SLOT, info.name[:30].encode("utf-16-le").ljust(len(NAME_SLOT), b"\0"))
    pack = io.BytesIO()
    with zipfile.ZipFile(pack, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("omnihub.json", json.dumps({"name": info.name, "id": info.package, "version": info.version, "pc": pc, "width": size[0], "height": size[1]}))
        for p, name in files:
            z.write(p, "app/" + name)
    data = shell + pack.getvalue() + len(pack.getvalue()).to_bytes(4, "little") + MARK
    swap(target, data)
    return len(data)


def build_site(folder: Path, target: Path) -> int:
    """A website as one zip, ready to upload to any web host."""
    files = apk.web_files(folder)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p, name in files:
            z.write(p, name)
    return target.stat().st_size


def check_exe(exe: Path, script: str = "") -> tuple[dict[str, Any], bytes]:
    """Really opens the finished program, out of sight and with empty data. Returns what it reported, and a picture of its window."""
    with tempfile.TemporaryDirectory(prefix="omnihub-check-", ignore_cleanup_errors=True) as tmp:
        (Path(tmp) / "script.js").write_text(script, "utf-8")
        try:
            subprocess.run([str(exe), "--check", tmp], timeout=90, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            return {"failed": "The program did not answer for 90 seconds."}, b""
        report, shot = Path(tmp, "report.json"), Path(tmp, "shot.png")
        return (json.loads(report.read_text("utf-8")) if report.is_file() else {"failed": "The program closed before it showed anything."}), shot.read_bytes() if shot.is_file() else b""


def swap(target: Path, data: bytes) -> None:
    """A running program cannot be overwritten, but it can be moved aside."""
    target.parent.mkdir(parents=True, exist_ok=True)
    for old in target.parent.glob(f"{target.stem}.old*"):
        try:
            old.unlink()
        except OSError:
            pass  # still running
    try:
        target.write_bytes(data)
    except PermissionError:
        target.replace(target.with_name(f"{target.stem}.old{int(time.time())}"))
        target.write_bytes(data)


def app_id(exe: Path) -> str:
    """The package name inside a program that was made here, or nothing for any other program."""
    data = exe.read_bytes()
    if not data.endswith(MARK):
        return ""
    size = int.from_bytes(data[-12:-8], "little")
    with zipfile.ZipFile(io.BytesIO(data[-12 - size:-12])) as z:
        return json.loads(z.read("omnihub.json"))["id"]


def made_here(exe: Path) -> bool:
    return bool(app_id(exe))


def install_exe(exe: Path, name: str) -> Path:
    home = Path(os.environ["LOCALAPPDATA"], "Programs", "OmniHub Apps", exe.stem, exe.name)
    swap(home, exe.read_bytes())
    done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SHORTCUTS], capture_output=True, text=True, errors="replace", timeout=60, creationflags=NO_WINDOW,
                   env=os.environ | {"OMNI_NAME": exe.stem, "OMNI_EXE": str(home), "OMNI_ID": app_id(exe)})
    if done.returncode:
        raise RuntimeError("Windows could not add it to the Start menu. " + next((x.strip() for x in done.stderr.splitlines() if x.strip()), ""))
    return home


def picture(png: bytes) -> dict[str, Any]:
    return {"type": "image", "media_type": "image/png", "data": base64.b64encode(png).decode()}
