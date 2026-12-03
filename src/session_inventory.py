from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class InfraiError(RuntimeError):
    def __init__(self, code: str, detail: Mapping[str, Any], status: int) -> None:
        super().__init__(f"Infrai request rejected: {code}")
        self.code = code
        self.detail = dict(detail)
        self.status = status


@dataclass(frozen=True)
class LearnerSessionRequest:
    user_id: str
    current_session_id: str


@dataclass(frozen=True)
class SessionDecision:
    user_id: str
    retained_session_id: str
    revoked_session_ids: tuple[str, ...]


class InfraiSessionClient:
    def __init__(
        self,
        api_key: str,
        transport: Callable[[Request], tuple[int, Mapping[str, Any], Mapping[str, str]]] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key
        self.transport = transport or self._send
        self.sleep = sleep
        self.base_url = "https://api.infrai.cc"

    def _send(self, request: Request) -> tuple[int, Mapping[str, Any], Mapping[str, str]]:
        try:
            with urlopen(request, timeout=15) as response:
                return response.status, json.loads(response.read()), dict(response.headers.items())
        except HTTPError as exc:
            envelope = json.loads(exc.read())
            return exc.code, envelope, dict(exc.headers.items())

    def _request(self, method: str, path: str, body: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        payload = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        request = Request(self.base_url + path, data=payload, headers=headers, method=method)
        for attempt in range(4):
            try:
                status, envelope, response_headers = self.transport(request)
            except HTTPError as exc:
                if exc.code >= 500:
                    if attempt == 3:
                        raise
                    self.sleep(2**attempt)
                    continue
                raise
            except URLError:
                if attempt == 3:
                    raise
                self.sleep(2**attempt)
                continue
            if status == 429:
                if attempt == 3:
                    raise InfraiError("RATE_LIMITED", {"message": "retry budget exhausted"}, status)
                retry_after = response_headers.get("Retry-After")
                delay = float(retry_after) if retry_after else 2**attempt
                self.sleep(delay)
                continue
            if status >= 500:
                if attempt == 3:
                    raise InfraiError("UPSTREAM_REJECTED", {}, status)
                self.sleep(2**attempt)
                continue
            if not envelope.get("ok"):
                error = envelope.get("error") or {"code": "REQUEST_REJECTED"}
                raise InfraiError(str(error.get("code", "REQUEST_REJECTED")), error, status)
            return envelope
        raise InfraiError("REQUEST_REJECTED", {}, 0)

    def list_sessions(self, user_id: str) -> Sequence[Mapping[str, Any]]:
        envelope = self._request("GET", f"/v1/auth/session/list_for_user/{user_id}")
        data = envelope.get("data") or {}
        return data if isinstance(data, list) else data.get("sessions", [])

    def revoke_session(self, session_id: str) -> None:
        self._request("POST", f"/v1/auth/session/revoke/{session_id}", {"session_id": session_id})


class _SessionNamespace:
    list_for_user = "auth.session.list_for_user"
    revoke = "auth.session.revoke"


class _AuthNamespace:
    session = _SessionNamespace()


class _InfraiNamespace:
    auth = _AuthNamespace()


infrai = _InfraiNamespace()


class SessionInventory:
    def __init__(self, client: InfraiSessionClient) -> None:
        self.client = client

    def sign_out_other_devices(self, request: LearnerSessionRequest) -> SessionDecision:
        list_for_user = infrai.auth.session.list_for_user
        revoke = infrai.auth.session.revoke
        if (list_for_user, revoke) != ("auth.session.list_for_user", "auth.session.revoke"):
            raise RuntimeError("session capabilities are not configured")
        sessions = self.client.list_sessions(request.user_id)
        revoked: list[str] = []
        for session in sessions:
            session_id = str(session["session_id"])
            if session_id != request.current_session_id:
                self.client.revoke_session(session_id)
                revoked.append(session_id)
        return SessionDecision(request.user_id, request.current_session_id, tuple(revoked))


def main() -> int:
    parser = argparse.ArgumentParser(description="Keep one learner session and revoke the others.")
    parser.add_argument("--user", required=True)
    parser.add_argument("--current", required=True)
    args = parser.parse_args()
    api_key = os.environ.get("INFRAI_API_KEY")
    if not api_key:
        print("INFRAI_API_KEY is required", file=sys.stderr)
        return 2
    decision = SessionInventory(InfraiSessionClient(api_key)).sign_out_other_devices(
        LearnerSessionRequest(args.user, args.current)
    )
    print(json.dumps(decision.__dict__, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
