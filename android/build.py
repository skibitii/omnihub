"""Builds the two Android pieces. Only needed after changing the files in this folder, or for a release of the app.

template.apk   the empty shell that OmniHub puts apps into (shipped inside OmniHub)
OmniHub.apk    OmniHub itself, when a built interface and a signing key file are given

usage: python build.py <jdk folder> <build-tools folder> <android.jar> [<interface folder> <key file> <version> <output .apk>]
"""
import io
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))
from omnihub import apk  # noqa: E402

jdk, tools, jar = (Path(p) for p in sys.argv[1:4])
out = HERE / "out"
TEMPLATE = HERE.parent / "backend/omnihub/template.apk"


def run(*cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def build(manifest: str, sources: list[str], extra: list[str], target: Path) -> None:
    shutil.rmtree(out, ignore_errors=True)
    (out / "classes").mkdir(parents=True)
    res = out / "res"
    shutil.copytree(HERE / "res", res)
    if not extra:
        (res / "drawable-nodpi/icon_small.png").unlink()  # only OmniHub shows notifications
    run(tools / "aapt2.exe", "compile", "--dir", res, "--no-crunch", "-o", out / "res.zip")
    run(tools / "aapt2.exe", "link", "-I", jar, "--manifest", HERE / manifest, "--java", out / "gen", "--custom-package", "app.omnihub.shell", *extra,
        "-o", out / "base.apk", out / "res.zip")
    java = [p for s in sources for p in (HERE / "src/app/omnihub" / s).glob("*.java")]
    run(jdk / "bin/javac.exe", "-nowarn", "-Xlint:-options", "--release", "17", "-encoding", "utf-8", "-classpath", jar, "-d", out / "classes", *java,
        out / "gen/app/omnihub/shell/R.java")
    run(jdk / "bin/java.exe", "-cp", tools / "lib/d8.jar", "com.android.tools.r8.D8", "--release", "--min-api", "26", "--lib", jar, "--output", out,
        *(out / "classes").rglob("*.class"))
    shutil.copy(out / "base.apk", target)
    with zipfile.ZipFile(target, "a", zipfile.ZIP_DEFLATED) as z:
        z.write(out / "classes.dex", "classes.dex")


def placeholder(name: str, alpha: int) -> None:  # every app gets its own pictures
    Image.new("RGBA", (432, 432), (24, 25, 28, alpha)).save(HERE / f"res/drawable-nodpi/{name}.png")


placeholder("icon_back", 255)
placeholder("icon_front", 0)
build("AndroidManifest.xml", ["shell"], [], TEMPLATE)
print(TEMPLATE, TEMPLATE.stat().st_size, "bytes")

if len(sys.argv) > 4:
    ui, key, version, target = Path(sys.argv[4]), Path(sys.argv[5]), sys.argv[6], Path(sys.argv[7])
    code = sum(int(n) * 1000 ** i for i, n in enumerate(reversed(version.split("."))))
    base = HERE / "omnihub-base.apk"
    build("OmniHub.xml", ["shell", "remote"], ["--version-name", version, "--version-code", str(code), "--replace-version"], base)
    front = Image.new("RGBA", (432, 432), (0, 0, 0, 0))
    art = Image.open(HERE / "icon.png").convert("RGBA").resize((250, 250), Image.Resampling.LANCZOS)
    front.alpha_composite(art, (91, 91))
    if not key.is_file():
        key.write_text(apk.new_key("OmniHub"))
    buf = io.BytesIO()
    with zipfile.ZipFile(base) as src, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("resources.arsc", (1981, 1, 1, 1, 1, 2)), src.read("resources.arsc"), zipfile.ZIP_STORED)  # first, so it is aligned
        for name in src.namelist():
            data = src.read(name)
            if name.endswith("/icon_front.png"):
                b = io.BytesIO()
                front.save(b, "PNG")
                data = b.getvalue()
            if name != "resources.arsc":
                z.writestr(name, data)
        z.write(TEMPLATE, "assets/template.bin")
        z.write(TEMPLATE.with_name("template.exe"), "assets/windows.bin")
        for path, name in apk.web_files(ui):
            z.write(path, f"assets/www/{name}")
    base.unlink()
    target.write_bytes(apk.sign(buf.getvalue(), key.read_text()))
    print(target, target.stat().st_size, "bytes")
shutil.rmtree(out, ignore_errors=True)
