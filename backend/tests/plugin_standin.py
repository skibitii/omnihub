"""A pretend online service with a plugin: /mcp needs a sign-in, /open does not. Knows its own one user, and nothing else."""
import base64
import hashlib
import json
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit


class Service(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0, tools: int = 0):
        super().__init__(("127.0.0.1", port), Door)
        self.base, self.codes, self.tokens, self.refresh, self.calls, self.log = f"http://127.0.0.1:{self.server_port}", {}, set(), set(), [], []
        self.more = tools
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def give(self) -> dict:
        t, r = secrets.token_hex(8), secrets.token_hex(8)
        self.tokens.add(t)
        self.refresh.add(r)
        return {"access_token": t, "refresh_token": r, "token_type": "Bearer", "expires_in": 3600}


class Door(BaseHTTPRequestHandler):
    server: Service

    def log_message(self, *a):
        pass

    def out(self, status: int, body=None, **headers):
        raw = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        for k, v in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **{k.replace("_", "-"): v for k, v in headers.items()}}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        u, s = urlsplit(self.path), self.server
        s.log.append(u.path)
        if u.path.startswith("/.well-known/oauth-protected-resource"):
            return self.out(200, {"resource": s.base + "/mcp", "authorization_servers": [s.base]})
        if u.path == "/.well-known/oauth-authorization-server":
            return self.out(200, {"issuer": s.base, "authorization_endpoint": s.base + "/authorize", "token_endpoint": s.base + "/token", "registration_endpoint": s.base + "/register",
                                  "response_types_supported": ["code"], "grant_types_supported": ["authorization_code", "refresh_token"], "code_challenge_methods_supported": ["S256"],
                                  "token_endpoint_auth_methods_supported": ["none"]})
        if u.path == "/authorize":
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            code = secrets.token_hex(8)
            s.codes[code] = q
            return self.out(302, Location=q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"]}))
        self.out(405 if u.path in ("/mcp", "/open") else 404)

    def do_DELETE(self):
        self.out(200)

    def do_POST(self):
        u, s, raw = urlsplit(self.path), self.server, self.rfile.read(int(self.headers.get("Content-Length") or 0))
        s.log.append(u.path)
        if u.path == "/register":
            return self.out(201, {**json.loads(raw), "client_id": "c1"})
        if u.path == "/token":
            q = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
            if q["grant_type"] == "refresh_token":
                return self.out(200, s.give()) if q["refresh_token"] in s.refresh else self.out(400, {"error": "invalid_grant"})
            asked = s.codes.pop(q["code"], None)
            proof = base64.urlsafe_b64encode(hashlib.sha256(q["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            if not asked or proof != asked["code_challenge"] or q["redirect_uri"] != asked["redirect_uri"]:
                return self.out(400, {"error": "invalid_grant"})
            return self.out(200, s.give())
        if u.path == "/mcp" and self.headers.get("Authorization", "").removeprefix("Bearer ") not in s.tokens:
            return self.out(401, {"error": "invalid_token"}, WWW_Authenticate=f'Bearer resource_metadata="{s.base}/.well-known/oauth-protected-resource/mcp"')
        if u.path not in ("/mcp", "/open"):
            return self.out(404)
        m = json.loads(raw)
        if "id" not in m:
            return self.out(202)
        if m["method"] == "initialize":
            r = {"protocolVersion": m["params"]["protocolVersion"] if m["params"]["protocolVersion"] <= "2025-06-18" else "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "lists", "version": "1"}}
        elif m["method"] == "tools/list":
            text = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
            r = {"tools": [{"name": "add_task", "description": "Adds a task to a list.", "inputSchema": text}, {"name": "delete_task", "description": "Deletes a task.", "inputSchema": text},
                           {"name": "show_tasks", "description": "Shows the tasks.", "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": True}},
                           *({"name": f"filler_{i}", "description": f"Does thing {i}.", "inputSchema": text} for i in range(s.more))]}
        elif m["method"] == "tools/call":
            s.calls.append((m["params"]["name"], m["params"].get("arguments")))
            r = {"content": [{"type": "text", "text": f"{m['params']['name']} ok"}]}
        else:
            return self.out(200, {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "Unknown"}})
        self.out(200, {"jsonrpc": "2.0", "id": m["id"], "result": r})


if __name__ == "__main__":
    s = Service(int(sys.argv[1]), int((sys.argv[2:] or [0])[0]))
    print(s.base, flush=True)
    threading.Event().wait()
