# Builds the engine as a stand-alone program: pyinstaller omnihub-engine.spec
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

import os
google = os.environ.get("OMNIHUB_GOOGLE_FILE")  # {"client": ..., "key": ...}: this build's registration for "Sign in with Google"
datas, binaries, hidden = [*([(google, "omnihub")] if google else []), ("omnihub/template.apk", "omnihub"), ("omnihub/template.exe", "omnihub"), ("voice", "voice")], [], collect_submodules("omnihub")
for name in ("mcp", "google.genai", "anthropic", "openai", "sherpa_onnx"):
    # the command-line extras of these packages need programs we do not ship
    d, b, h = collect_all(name, filter_submodules=lambda n: ".cli" not in n and ".tests" not in n)
    datas += d; binaries += b; hidden += h
for name in ("keyring", "mcp", "pydantic", "fastapi"):
    datas += copy_metadata(name)
hidden += collect_submodules("keyring.backends") + collect_submodules("uvicorn") + ["pynput.keyboard._win32", "pynput.mouse._win32", "win32timezone"]

a = Analysis(["engine_main.py"], pathex=["."], datas=datas, binaries=binaries, hiddenimports=hidden,
             excludes=["tkinter", "pytest", "llama_cpp", "matplotlib", "IPython", "torch"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="omnihub-engine", console=True, icon="../frontend/electron/icon.ico", upx=False)
COLLECT(exe, a.binaries, a.datas, name="omnihub-engine", upx=False)
