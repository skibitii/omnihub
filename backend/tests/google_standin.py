"""A pretend Google for tests: signing in, and the hidden folder of an app in somebody's Drive. python google_standin.py 9561"""
import base64
import hashlib
import json
import re
import secrets
import sys
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

SCOPE = "https://www.googleapis.com/auth/drive.appdata"


class Google(ThreadingHTTPServer):
    def __init__(self, port: int = 0):
        super().__init__(("127.0.0.1", port), Door)
        self.base = f"http://127.0.0.1:{self.server_port}"
        self.codes, self.access, self.refresh, self.files, self.big = {}, set(), set(), {}, {}
        self.grant, self.fail, self.email = f"openid email {SCOPE}", [], "someone@example.com"
        self.older = 0  # seconds that new files are pretended to be older
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def names(self) -> set[str]:
        return {f["name"] for f in self.files.values()}


class Door(BaseHTTPRequestHandler):
    server: Google

    def log_message(self, *a):
        pass

    def out(self, status, body=None, raw=None, **headers):
        raw = raw.encode() if raw is not None else b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        for k, v in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def handle_all(self):
        u, s = urlsplit(self.path), self.server
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if u.path == "/auth":
            assert q["code_challenge_method"] == "S256" and q["access_type"] == "offline" and SCOPE in q["scope"], q
            code = secrets.token_hex(8)
            s.codes[code] = q
            return self.out(302, Location=q["redirect_uri"] + "?" + urlencode({"state": q["state"], "code": code, "scope": s.grant}))
        if u.path == "/token":
            f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
            if f["grant_type"] == "refresh_token":
                if f["refresh_token"] not in s.refresh:
                    return self.out(400, {"error": "invalid_grant"})
                more = {}
            else:
                asked = s.codes.pop(f["code"], None)
                proof = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                if not asked or asked["code_challenge"] != proof or asked["redirect_uri"] != f["redirect_uri"] or asked["client_id"] != f["client_id"]:
                    return self.out(400, {"error": "invalid_grant"})
                r = secrets.token_hex(8)
                s.refresh.add(r)
                who = base64.urlsafe_b64encode(json.dumps({"email": s.email}).encode()).rstrip(b"=").decode()
                more = {"refresh_token": r, "id_token": f"x.{who}.x"}
            t = secrets.token_hex(8)
            s.access.add(t)
            return self.out(200, {"access_token": t, "expires_in": 3600, "scope": s.grant, "token_type": "Bearer", **more})
        if u.path == "/revoke":
            s.refresh.discard(parse_qs(body.decode()).get("token", [""])[0])
            return self.out(200, {})
        if u.path.startswith("/big/"):
            id_, meta = s.big.pop(u.path[5:])
            return self.keep(id_, meta, body.decode())
        if self.headers.get("Authorization", "").removeprefix("Bearer ") not in s.access:
            return self.out(401, {"error": {"code": 401}})
        if s.fail:
            status, why = s.fail.pop(0)
            return self.out(status, {"error": {"errors": [{"reason": why}]}})
        m = re.fullmatch(r"(/upload)?/drive/v3/files(?:/(\w+))?", u.path)
        id_ = m[2]
        if id_ and id_ not in s.files:
            return self.out(404, {})
        if m[1]:
            if q["uploadType"] == "resumable":
                key = secrets.token_hex(6)
                s.big[key] = (id_, json.loads(body))
                return self.out(200, Location=f"{s.base}/big/{key}")
            line = re.search(r"boundary=(\S+)", self.headers["Content-Type"])[1]
            _, meta, text, _ = body.decode().split(f"--{line}")
            return self.keep(id_, json.loads(meta.split("\r\n\r\n", 1)[1]), text.split("\r\n\r\n", 1)[1].removesuffix("\r\n"))
        if self.command == "DELETE":
            del s.files[id_]
            return self.out(204)
        if id_:
            return self.out(200, raw=s.files[id_]["text"])
        assert q["spaces"] == "appDataFolder", q
        to = re.fullmatch(r"appProperties has \{ key='to' and value='(\w+)' \}", q["q"])[1] if "q" in q else None
        return self.out(200, {"files": [{k: v for k, v in f.items() if k != "text"} for f in s.files.values() if to in (None, f["appProperties"].get("to"))]})

    def keep(self, id_, meta, text):
        s = self.server
        if not id_:
            assert meta["parents"] == ["appDataFolder"], meta
            id_ = "f" + secrets.token_hex(8)
            s.files[id_] = {"id": id_, "name": meta["name"], "createdTime": f"{datetime.fromtimestamp(time.time() - s.older, UTC):%Y-%m-%dT%H:%M:%S.%fZ}"}
        s.files[id_] |= {"appProperties": meta["appProperties"], "text": text}
        self.out(200, {"id": id_})

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = handle_all


if __name__ == "__main__":
    print(Google(int(sys.argv[1])).base, flush=True)
    threading.Event().wait()
