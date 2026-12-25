"""Makes omnihub/template.exe, the program every Windows app from OmniHub is made of. Needs Windows, whose .NET Framework includes the compiler.

Microsoft.Web.WebView2.*.dll and WebView2Loader.dll come from Microsoft's NuGet package Microsoft.Web.WebView2 1.0.4402.50 (see LICENSE.txt and NOTICE.txt)."""
import os
import struct
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE.parent / "omnihub/template.exe"
CSC = Path(os.environ["WINDIR"], "Microsoft.NET/Framework64/v4.0.30319/csc.exe")
SIZES = (16, 24, 32, 48, 64, 128, 256)


def room(size: int) -> int:
    return size * size * 4 + size + 1024  # more than the largest possible PNG of that size


with tempfile.TemporaryDirectory() as tmp:
    slots = [f"OMNIHUB_ICON_{s:03}".encode().ljust(room(s), b"\0") for s in SIZES]
    head, at = struct.pack("<HHH", 0, 1, len(SIZES)), 6 + 16 * len(SIZES)
    for s, slot in zip(SIZES, slots):
        head += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(slot), at)
        at += len(slot)
    Path(tmp, "app.ico").write_bytes(head + b"".join(slots))
    parts = [HERE / n for n in ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll")]
    r = subprocess.run([str(CSC), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", f"/out:{OUT}", "/win32icon:app.ico", f"/win32manifest:{HERE / 'app.manifest'}",
                        f"/resource:{HERE / 'LICENSE.txt'},WebView2-LICENSE.txt", *(f"/resource:{p},{p.name}" for p in parts), *(f"/r:{p}" for p in parts[:2]),
                        "/r:System.IO.Compression.dll", "/r:System.Web.Extensions.dll", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:Microsoft.VisualBasic.dll",
                        str(HERE / "Program.cs")], cwd=tmp, capture_output=True, text=True)
    print(r.stdout)
    r.check_returncode()
print(OUT, OUT.stat().st_size)
