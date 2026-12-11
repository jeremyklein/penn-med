"""A stand-in for Anypoint Flex Gateway, for tests only.

It applies the same policies, in the same order, that scripts/anypoint_api_gateway.py configures on the real
gateway, and answers the way the Flex Gateway documentation says each policy answers. What it lets through goes
to the real upstream code (demo/apilane.py) with the system of record's key added.
"""

import json as jsonlib
import time

import jwt
from django.test import Client

from demo import apilane
from demo.followup import Reply

GATEWAY = "https://flex.test/sor-fhir-api"
UPSTREAM = "https://tunnel.test/sor"


class FakeFlex:
    def __init__(self, client_id: str, client_secret: str, limit: int = 5, window_s: int = 1):
        self.app = (client_id, client_secret)
        self.contract = "APPROVED"
        self.limit, self.window_s = limit, window_s
        self.window_start, self.used = 0.0, 0
        self.django = Client()
        self.seen = []  # (method, path, status) of everything sent to the gateway

    # -- what Anypoint API Manager does when an operator revokes or restores the contract --
    def set_contract(self, action: str, broker: str = "", app_name: str = "") -> dict:
        self.contract = "REVOKED" if action == "revoke" else "APPROVED"
        return {"action": action, "broker": broker, "application": app_name, "api_instance": 4242, "contract": 77, "how": "fake", "confirmed_at": time.time()}

    def send(self, method: str, url: str, headers: dict | None = None, json: dict | None = None, data: dict | None = None) -> Reply:
        headers = dict(headers or {})
        if url.startswith(UPSTREAM):  # someone going around the gateway: nothing is added
            return self._upstream(method, url[len(UPSTREAM):], headers, json, data)
        assert url.startswith(GATEWAY), url
        path = url[len(GATEWAY):]
        reply = self._policies(method, path, headers) or self._upstream(method, path, {**headers, apilane.KEY_HEADER: apilane.gateway_key()}, json, data)
        self.seen.append((method, path, reply.status))
        return reply

    def _policies(self, method: str, path: str, headers: dict) -> Reply | None:
        # Client ID Enforcement
        if not headers.get("client_id"):
            return Reply(401, {"error": "Client ID is not present"}, {"www-authenticate": "Client-ID-Enforcement"})
        if (headers.get("client_id"), headers.get("client_secret")) != self.app or self.contract != "APPROVED":
            return Reply(401, {"error": "Authentication Attempt Failed"}, {"www-authenticate": "Client-ID-Enforcement"})
        # SLA-based rate limiting: fixed windows, per client
        now = time.time()
        if now - self.window_start >= self.window_s:
            self.window_start, self.used = now, 0
        reset_ms = str(int((self.window_start + self.window_s - now) * 1000))
        if self.used >= self.limit:
            return Reply(429, {"error": "Quota exceeded; requests blocked until the current window finishes"},
                         {"x-ratelimit-limit": str(self.limit), "x-ratelimit-remaining": "0", "x-ratelimit-reset": reset_ms})
        self.used += 1
        # JWT Validation, on FHIR paths only
        if path.startswith("/fhir/"):
            bearer = headers.get("Authorization", "")
            if not bearer.startswith("Bearer "):
                return Reply(400, {"error": "Token was not provided in the request"})
            try:
                claims = jwt.decode(bearer[7:], apilane.public_key_pem(), algorithms=["RS256"], audience=apilane.AUDIENCE)
            except jwt.PyJWTError:
                return Reply(401, {"error": "Invalid token"})
            if method in ("POST", "PUT", "PATCH", "DELETE") and claims.get(apilane.WRITE_CLAIM) != "true":
                return Reply(401, {"error": "Invalid token: required claim validation failed"})
        return None

    def _upstream(self, method: str, path: str, headers: dict, json, data) -> Reply:
        send = {k: v for k, v in headers.items()}
        if data is not None:
            response = self.django.post(f"/sor{path}", data=data, headers=send)
        else:
            response = self.django.generic(method, f"/sor{path}", data=jsonlib.dumps(json) if json is not None else "", content_type="application/json", headers=send)
        return Reply(response.status_code, response.json(), {k.lower(): v for k, v in response.headers.items()})
