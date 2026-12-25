"""A stand-in for OpenAI's sign-in and for requests that a ChatGPT plan pays for. It is as strict as OpenAI's documentation:
https://developers.openai.com/siwc/token-sharing-open-source. Nobody's account is needed to test with it.

    python tests/openai_standin.py 9557     (then OMNIHUB_OPENAI_AUTH=http://127.0.0.1:9557, OMNIHUB_OPENAI_API=http://127.0.0.1:9557/v1)
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys
import time
import uuid
from urllib.parse import parse_qsl, urlencode, urlparse

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
FORBIDDEN = {"background", "conversation", "max_output_tokens", "max_tool_calls", "metadata", "moderation", "multi_agent", "prompt",
             "prompt_cache_retention", "safety_identifier", "temperature", "top_logprobs", "top_p", "truncation", "user", "previous_response_id"}
MODELS = [("gpt-6.3-astra", "GPT-6.3 Astra", "list"), ("gpt-6.2-sol", "GPT-6.2 Sol", "list"), ("gpt-6.1-terra", "GPT-6.1 Terra", "list"),
          ("gpt-6-luna", "GPT-6 Luna", "list"), ("internal-review", "Internal", "hide")]


class OpenAI:
    def __init__(self, url: str):
        self.url = url
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.asked: list[dict] = []     # what the app sent when it opened the sign-in page
        self.requests: list[dict] = []  # what the app sent to the model
        self.codes: dict[str, dict] = {}
        self.access: dict[str, float] = {}
        self.refresh: dict[str, str] = {}
        self.revoked: list[str] = []
        self.renewed = 0
        self.scopes, self.sub, self.lifetime, self.fail, self.wrong = SCOPES, "user-1", 3600, None, {}
        self.reply = lambda body: {"text": "Hello from the stand-in."}
        self.app = self._app()

    def _tokens(self, client: str, nonce: str = "") -> dict:
        access, refresh = f"at_{uuid.uuid4().hex}", f"rt_{uuid.uuid4().hex}"
        self.access[access], self.refresh[refresh] = time.time() + self.lifetime, client
        claims = {"iss": self.url, "aud": client, "sub": self.sub, "email": "someone@example.com", "nonce": nonce,
                  "iat": int(time.time()), "exp": int(time.time()) + 3600, **self.wrong}
        return {"access_token": access, "refresh_token": refresh, "expires_in": self.lifetime, "scope": self.scopes, "token_type": "Bearer",
                "id_token": jwt.encode(claims, self.key, "RS256", {"kid": "k1"})}

    def _app(self) -> FastAPI:
        app = FastAPI()
        bad = lambda code, status=400: JSONResponse({"error": code, "error_description": code}, status)  # noqa: E731

        @app.get("/.well-known/jwks.json")
        async def jwks():
            return {"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key())), "kid": "k1", "alg": "RS256", "use": "sig"}]}

        @app.get("/api/accounts/authorize")
        async def authorize(req: Request):
            q = dict(req.query_params)
            self.asked.append(q)
            back = urlparse(q["redirect_uri"])
            first = q["client_id"] == "dynamic_agent_client"
            if (back.hostname != "127.0.0.1" or back.path != "/auth/callback" or q["scope"] != SCOPES or q["resource"] != "https://api.openai.com/v1"
                    or q["code_challenge_method"] != "S256" or not q["ext_agent_host_id"].startswith("urn:uuid:") or first != ("agent_name_hint" in q)):
                return bad("invalid_request")
            client = f"oaiapp_{uuid.uuid4().hex[:12]}" if first else q["client_id"]
            code = uuid.uuid4().hex
            self.codes[code] = {"client": client, "nonce": q["nonce"], "challenge": q["code_challenge"], "redirect": q["redirect_uri"]}
            return RedirectResponse(q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"], "client_id": client, "iss": self.url}))

        @app.post("/api/accounts/oauth/token")
        async def token(req: Request):
            f = dict(parse_qsl((await req.body()).decode()))
            if f.get("resource") != "https://api.openai.com/v1" or "client_secret" in f:
                return bad("invalid_target")
            if f["grant_type"] == "refresh_token":
                if "scope" in f:
                    return bad("invalid_scope")
                if self.refresh.pop(f["refresh_token"], None) != f["client_id"]:  # each one works once
                    return bad("refresh_token_reused")
                self.renewed += 1
                return self._tokens(f["client_id"])
            c = self.codes.pop(f["code"], None)
            proof = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            if not c or c["client"] != f["client_id"] or c["challenge"] != proof or c["redirect"] != f["redirect_uri"]:
                return bad("invalid_grant")
            return self._tokens(c["client"], c["nonce"])

        @app.post("/api/accounts/oauth/revoke")
        async def revoke(req: Request):
            f = dict(parse_qsl((await req.body()).decode()))
            self.revoked.append(f["token"])
            self.refresh.pop(f["token"], None)
            return {}

        def refused(req: Request) -> JSONResponse | None:
            if self.access.get(req.headers.get("authorization", "").removeprefix("Bearer "), 0) < time.time():
                return JSONResponse({"detail": "Unauthorized"}, 401)
            return None

        @app.get("/v1/models")
        async def models(req: Request):
            return refused(req) or {"models": [{"slug": s, "display_name": n, "visibility": v} for s, n, v in MODELS]}

        @app.post("/v1/responses")
        async def responses(req: Request):
            if no := refused(req):
                return no
            body = await req.json()
            self.requests.append(body)
            err = lambda code, param=None, status=400: JSONResponse({"error": {"message": code, "type": "invalid_request_error", "code": code, "param": param}}, status)  # noqa: E731
            if self.fail:
                return err(*self.fail)
            unsupported = "subscription_sharing_unsupported_capability"
            if hit := FORBIDDEN & body.keys():
                return err(unsupported, sorted(hit)[0])
            if body.get("store") is not False or body.get("stream") is not True or not isinstance(body.get("input"), list):
                return err(unsupported, "store")
            if any(t.get("type") != "namespace" for t in body.get("tools", [])):
                return err(unsupported, "tools")
            if any(i.get("role") in ("system", "developer") for i in body["input"]):
                return err(unsupported, "input")
            if any(i.get("type") == "function_call" and "namespace" not in i for i in body["input"]):
                return err("invalid_function_call", "input")
            if body["model"] not in [m[0] for m in MODELS]:
                return err(unsupported, "model")
            r = self.reply(body)
            if isinstance(r, str):
                r = {"text": r}

            async def events():
                rid, out, n = f"resp_{uuid.uuid4().hex}", [], 0
                base = {"id": rid, "object": "response", "created_at": time.time(), "model": body["model"], "parallel_tool_calls": True, "tool_choice": "auto",
                        "tools": body.get("tools", []), "error": None, "incomplete_details": None, "instructions": None, "metadata": {}}

                def ev(kind, **d):
                    nonlocal n
                    n += 1
                    return f"event: {kind}\ndata: {json.dumps({'type': kind, 'sequence_number': n, **d})}\n\n"
                yield ev("response.created", response={**base, "status": "in_progress", "output": []})
                if r.get("failed"):
                    yield ev("response.failed", response={**base, "status": "failed", "output": [], "error": {"code": r["failed"], "message": r["failed"]}})
                    return
                if r.get("text"):
                    item = {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": r["text"], "annotations": []}]}
                    yield ev("response.output_item.added", output_index=0, item={**item, "content": []})
                    yield ev("response.content_part.added", item_id="msg_1", output_index=0, content_index=0, part={"type": "output_text", "text": "", "annotations": []})
                    yield ev("response.output_text.delta", item_id="msg_1", output_index=0, content_index=0, delta=r["text"], logprobs=[])
                    yield ev("response.output_item.done", output_index=0, item=item)
                    out.append(item)
                for name, args in r.get("calls", []):
                    item = {"type": "function_call", "id": f"fc_{uuid.uuid4().hex[:8]}", "call_id": f"call_{uuid.uuid4().hex[:8]}", "name": name, "namespace": body["tools"][0]["name"],
                            "arguments": json.dumps(args), "status": "completed"}
                    yield ev("response.output_item.added", output_index=len(out), item={**item, "arguments": ""})
                    yield ev("response.function_call_arguments.delta", item_id=item["id"], output_index=len(out), delta=item["arguments"])
                    yield ev("response.output_item.done", output_index=len(out), item=item)
                    out.append(item)
                yield ev("response.completed", response={**base, "status": "completed", "output": out, "usage": {
                    "input_tokens": 100, "output_tokens": 20, "total_tokens": 120, "input_tokens_details": {"cached_tokens": 40}, "output_tokens_details": {"reasoning_tokens": 0}}})
            return StreamingResponse(events(), media_type="text/event-stream")
        return app


if __name__ == "__main__":
    import uvicorn
    port = int(sys.argv[1])
    host = sys.argv[2] if len(sys.argv) > 2 else f"http://127.0.0.1:{port}"
    uvicorn.run(OpenAI(host).app, host="127.0.0.1", port=port, log_level="info")
