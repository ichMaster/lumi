"""v5.7 (LUMI-373): the one way the panel reads an instance's owner routes.

The instance's token is read from its ``secrets.yaml`` here, on the panel's side, and goes into the request's header
only: it is never in an answer, an error line, an address or a log. Only GETs — a read never takes the instance's turn
lock and makes no model call; the panel's few POSTs (the probe, a switch, Run now) stay where their audit entries are.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from admin import readers as rd

Http = Callable[[str, dict], tuple[int, Any, float]]  # admin.health.urllib_http: (status, json or None, ms)
Raw = Callable[[str, dict], tuple[int, bytes, str]]  # admin.health.urllib_raw: (status, bytes, media type)
Params = Sequence[tuple[str, str]]


@dataclass(frozen=True)
class Answer:
    """An instance's answer: ``body`` for a 200 with a JSON object, else ``None`` and why — ``status`` (0: no answer),
    ``detail`` (the server's own line for a refusal)."""

    status: int
    body: dict | None = None
    why: str | None = None
    detail: str | None = None

    @property
    def missing(self) -> bool:
        """The server answered that it has no such route or thing: an older version, or a feature that is off."""
        return self.status == 404


class InstanceClient:
    def __init__(self, http: Http, raw: Raw) -> None:
        self._http, self._raw = http, raw

    @staticmethod
    def _url(inst: rd.Instance, path: str, params: Params) -> str:
        return f"{inst.url.rstrip('/')}{path}" + (f"?{urlencode(params)}" if params else "")

    def get(self, inst: rd.Instance, path: str, params: Params = ()) -> Answer:
        token = rd.server_token(inst)
        if not token:
            return Answer(0, why=f"{inst.name} has no server.token")
        status, body, _ms = self._http(self._url(inst, path, params), {"Authorization": f"Bearer {token}"})
        if status == 200 and isinstance(body, dict):
            return Answer(status, body)
        detail = body.get("detail") if isinstance(body, dict) else None
        return Answer(status, why=f"HTTP {status}" if status else "unreachable",
                      detail=detail if isinstance(detail, str) else None)

    def picture(self, inst: rd.Instance, path: str, params: Params = ()) -> tuple[int, bytes, str]:
        """``(200, bytes, media type)``; any other status with no bytes (0: no token or no answer)."""
        token = rd.server_token(inst)
        if not token:
            return 0, b"", ""
        status, data, media = self._raw(self._url(inst, path, params), {"Authorization": f"Bearer {token}"})
        return (status, data, media) if status == 200 and data else (0 if status == 200 else status, b"", "")
