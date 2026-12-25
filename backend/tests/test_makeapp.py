"""Trying an app in a hidden browser, making a Windows program from it, and the limits of hands-free mode."""
import io
import os
import re

import pytest
from PIL import Image

from omnihub import apk, makeapp

from .test_agent import call, script

PAGE = """<!doctype html><html><head><meta name=viewport content="width=device-width"></head><body><input id=a><button id=b>Go</button><p id=o></p>
<script>b.onclick=()=>{o.textContent=a.value*2}</script>%s</body></html>"""
needs_browser = pytest.mark.skipif(not makeapp.browser(), reason="no Edge or Chrome")


@needs_browser
def test_a_page_is_used_like_a_person_would(tmp_path):
    (tmp_path / "index.html").write_text(PAGE % "")
    report, png = makeapp.try_page(tmp_path, "phone", "a.value='21'; b.click(); return o.textContent")
    assert report["result"] == "42" and "42" in report["text"] and not report["log"] and Image.open(io.BytesIO(png)).size == makeapp.SIZES["phone"]


@needs_browser
def test_an_app_that_reads_its_storage_first_is_not_seen_as_empty(tmp_path):
    (tmp_path / "index.html").write_text("""<!doctype html><body><script>
const q=indexedDB.open("box",1);q.onupgradeneeded=()=>q.result.createObjectStore("r").put("Pancakes","a");
q.onsuccess=()=>{const g=q.result.transaction("r").objectStore("r").get("a");g.onsuccess=()=>{document.body.append(g.result)}}</script>""")
    report, _ = makeapp.try_page(tmp_path, "phone", "await new Promise(r => setTimeout(r, 1500)); return document.body.textContent.includes('Pancakes')")
    assert report["result"] == "true" or report["result"] is True
    assert "Pancakes" in report["text"]


@needs_browser
def test_errors_are_reported(tmp_path):
    (tmp_path / "index.html").write_text(PAGE % "<script src=gone.js></script><script>nope()</script><div style='width:3000px'>x</div>")
    report, _ = makeapp.try_page(tmp_path, "phone", "")
    assert any("nope" in x for x in report["log"]) and any("gone.js" in x for x in report["log"]) and report["sideways"]


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_windows_program(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app/index.html").write_text(PAGE % "")
    out = tmp_path / "Tip.exe"
    assert makeapp.build_exe(tmp_path / "app", apk.AppInfo('Tip "Split"', symbol="💵"), out, pc=True) > 5000
    # The finished program really opens in its own window, without a browser or a web server, and can use the PC.
    report, png = makeapp.check_exe(out, """localStorage.x='kept'; a.value='21'; b.click(); const f=(await pc.folders()).app+'/omnihub-test.txt';
        const r=await pc.run("'é'+(1+1)"); return [o.textContent, location.protocol, localStorage.x, r.output.trim(), r.code, await pc.exists(f), (await pc.list('C:/')).some(x=>x.name=='Windows')]""")
    assert report["result"] == ["42", "https:", "kept", "é2", 0, False, True] and not report["log"] and Image.open(io.BytesIO(png)).width > 600
    assert "msedge".encode("utf-16-le") not in out.read_bytes()
    makeapp.build_exe(tmp_path / "app", apk.AppInfo("Plain"), out)  # without pc_access it has no way to reach the PC
    assert makeapp.check_exe(out, "return typeof window.pc")[0]["result"] == "undefined"
    makeapp.build_exe(tmp_path / "app", apk.AppInfo('Tip "Split"', symbol="💵"), out)
    assert out.read_bytes()[:2] == b"MZ" and makeapp.app_id(out) == "app.made.tipsplit"
    (tmp_path / "other.exe").write_bytes(b"MZ something else")
    assert not makeapp.made_here(tmp_path / "other.exe")


async def test_some_commands_ask_even_when_hands_free(kit, monkeypatch):
    # A harmless command stands in for the risky kind, so nothing can go wrong if this check ever breaks.
    monkeypatch.setattr("omnihub.engine.DANGER", re.compile("echo stand-in"))
    app = await kit.boot(script(call("run_command", command="echo stand-in"), "ok"))
    run = await kit.chat(permission="bypass")
    ask = await kit.approval()
    app.approvals.answer(ask["id"], "deny")
    await kit.settle(run)
    assert (await kit.messages())[-1]["parts"][0]["state"] == "denied"


async def test_all_files_only_when_allowed(kit):
    out = kit.folder / "elsewhere.txt"
    write = call("write_file", path=str(out), content="1")
    app = await kit.boot(script(write, "ok", write, call("read_file", path=str(kit.folder / "data" / "access-token")), "ok"))
    await kit.settle(await kit.chat())
    assert not out.exists()
    app.settings["general"]["file_access"] = "all"
    await kit.settle(await kit.chat())
    assert out.read_text() == "1"
    assert "off limits" in (await kit.messages())[-1]["parts"][1]["result"]
