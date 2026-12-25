"""The Android app maker: what goes into the file, and that a phone would accept its signature and layout."""
import io
import json
import struct
import zipfile

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from PIL import Image

from omnihub import apk

from .test_agent import call, script

KEY = apk.new_key()


@pytest.fixture
def web(tmp_path):
    folder = tmp_path / "app"
    (folder / "js").mkdir(parents=True)
    (folder / "index.html").write_text("<h1>Hi</h1>")
    (folder / "js" / "a.js").write_text("1")
    (folder / ".env").write_text("SECRET=1")
    (folder / "node_modules" / "x").mkdir(parents=True)
    (folder / "node_modules" / "x" / "i.js").write_text("1")
    return folder


def made(web, **info):
    out = web.parent / "out.apk"
    apk.build(web, apk.AppInfo(**({"name": "Water Log"} | info)), KEY, out)
    return out


def manifest(path):
    x = apk.BinaryXml(zipfile.ZipFile(path).read("AndroidManifest.xml"))
    perms = {x.text(x.attributes(c)["name"][2]).rsplit(".", 1)[-1] for k, c in x.chunks if k == x.START and x.name(c) == "uses-permission"}
    filters = sum(k == x.START and x.name(c) == "intent-filter" for k, c in x.chunks)
    return x, perms, filters


def test_files_and_manifest(web):
    out = made(web, permissions=["camera"], version="2.1")
    names = zipfile.ZipFile(out).namelist()
    assert {"assets/www/index.html", "assets/www/js/a.js", "classes.dex", "resources.arsc"} <= set(names)
    assert not [n for n in names if "node_modules" in n or ".env" in n]
    x, perms, filters = manifest(out)
    assert {"app.made.waterlog", "Water Log", "2.1"} <= set(x.strings)
    assert not [s for s in x.strings if "TEMPLATE" in s or s == "app.omnihub.template"]
    assert perms == {"INTERNET", "VIBRATE", "CAMERA"}
    assert filters == 1  # only OmniHub's own app answers pairing links


def test_names_from_other_languages(web):
    x, _, _ = manifest(made(web, name="水を飲む 💧", package="com.example.water"))
    assert "水を飲む 💧" in x.strings and "com.example.water" in x.strings


def test_stored_files_are_aligned(web):
    out = made(web)
    raw = out.read_bytes()
    for i in zipfile.ZipFile(out).infolist():
        if i.compress_type == zipfile.ZIP_STORED:
            n, e = struct.unpack_from("<HH", raw, i.header_offset + 26)
            assert (i.header_offset + 30 + n + e) % 4 == 0
    assert zipfile.ZipFile(out).getinfo("resources.arsc").compress_type == zipfile.ZIP_STORED  # Android 11 insists


def test_signature_matches_the_file(web):
    raw = made(web).read_bytes()
    end = raw.rfind(b"PK\x05\x06")
    directory = struct.unpack_from("<I", raw, end + 16)[0]
    assert raw[directory - 16:directory] == b"APK Sig Block 42"
    size = struct.unpack_from("<Q", raw, directory - 24)[0]
    block = raw[directory - size - 8:directory]
    cert = x509.load_pem_x509_certificate(json.loads(KEY)["cert"].encode())
    signers = block[8 + 12:]

    def take(b):
        n = struct.unpack_from("<I", b)[0]
        return b[4:4 + n], b[4 + n:]
    signer, _ = take(take(signers)[0])
    signed, rest = take(signer)
    sigs, _ = take(rest)
    signature = take(take(sigs)[0][4:])[0]
    cert.public_key().verify(signature, signed, ec.ECDSA(hashes.SHA256()))


@pytest.mark.parametrize("bad", [{"name": " "}, {"package": "nodots"}, {"package": "com.Example.x"}, {"color": "red"}, {"permissions": ["contacts"]}, {"orientation": "up"}])
def test_wrong_details_are_refused(web, bad):
    with pytest.raises(ValueError):
        made(web, **bad)


def test_needs_a_start_page(tmp_path):
    with pytest.raises(ValueError, match="index.html"):
        apk.build(tmp_path, apk.AppInfo("X"), KEY, tmp_path / "x.apk")


def test_icon_layers():
    for sym in ("", "W", "💧"):
        front = Image.open(io.BytesIO(apk.icons(apk.AppInfo("Water", symbol=sym))["icon_front"]))
        box = front.getbbox()
        assert box and box[0] > 60 and box[2] < 372, sym  # inside the part every phone shows


async def test_an_agent_builds_and_updates_an_app(kit):
    app = await kit.boot(script(call("write_file", path="water/index.html", content="<h1>Hi</h1>"), call("build_apk", folder="water", name="Water: Log"),
                                call("build_apk", folder="water", name="Water: Log", version="1.1"), "Done."))
    await kit.settle(await kit.chat())
    parts = [p for p in (await kit.messages())[-1]["parts"] if p.get("name") == "build_apk"]
    assert [p["state"] for p in parts] == ["done", "done"]
    assert parts[0]["file"]["path"] == "Water Log.apk" and (kit.workspace / "Water Log.apk").is_file()
    assert app.vault.get("android-signing-key")  # the same key again, or phones would refuse the update


async def test_the_folder_must_be_in_the_workspace(kit):
    await kit.boot(script(call("build_apk", folder="../..", name="X"), "ok"))
    await kit.settle(await kit.chat())
    part = (await kit.messages())[-1]["parts"][0]
    assert part["state"] == "error" and "outside the workspace" in part["result"]
