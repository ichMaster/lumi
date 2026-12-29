"""v5.7 (LUMI-373): the one way the panel reaches an instance's owner routes.

The instance's token is read from its ``secrets.yaml`` here, on the panel's side, and goes into the request's header
only: it is never in an answer, an error line, an address or a log. A GET never takes the instance's turn lock and makes
no model call. v5.8 (LUMI-378): a POST too — the corrections of the facts, named as the panel's (``X-Lumi-Client:
admin``), each with its audit entry in ``admin/app.py``; the probe, a switch and Run now keep their own calls there.
v5.10 (LUMI-388): the window's actions on her files too — an upload's bytes as they are, any file to save.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from admin import readers as rd

Http = Callable[[str, dict], tuple[int, Any, float]]  # admin.health.urllib_http: (status, json or None, ms)
Raw = Callable[..., tuple[int, bytes, str]]  # admin.health.urllib_raw: (url, headers, timeout=, limit=)
Post = Callable[..., tuple[int, Any, float]]  # admin.health.urllib_post: (url, headers, timeout=, body=)
File = Callable[..., tuple[int, bytes, str | None]]  # admin.health.urllib_file: (url, headers, timeout=, limit=)
Params = Sequence[tuple[str, str]]
CLIENT_ID = "admin"  # what the instance's logs name the panel's writes by
PICTURE_TIMEOUT_S = 20.0  # v5.9: a whole picture, up to 10 MB; v5.10: a file, up to 50 MB
WRITE_TIMEOUT_S = 20.0  # the server waits up to 2 s for a turn to end, then writes one file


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

    @property
    def old(self) -> bool:
        """v5.9: the server has no such route — its own 404 for a thing or a feature that is off carries a line. v5.11: a path
        it has for another verb alone (405) is no route either."""
        return self.status == 405 or (self.missing and self.detail in (None, "Not Found"))


class InstanceClient:
    def __init__(self, http: Http, raw: Raw, post: Post, file: File) -> None:
        self._http, self._raw, self._post, self._file = http, raw, post, file

    @staticmethod
    def _url(inst: rd.Instance, path: str, params: Params) -> str:
        return f"{inst.url.rstrip('/')}{path}" + (f"?{urlencode(params)}" if params else "")

    def get(self, inst: rd.Instance, path: str, params: Params = ()) -> Answer:
        token = rd.server_token(inst)
        if not token:
            return Answer(0, why=f"{inst.name} has no server.token")
        status, body, _ms = self._http(self._url(inst, path, params), {"Authorization": f"Bearer {token}"})
        return self._answer(status, body)

    def post(self, inst: rd.Instance, path: str, body: dict | bytes, params: Params = ()) -> Answer:
        """A write on the instance (``bytes``: an upload). Status 0 with ``why`` "unreachable" doesn't say that nothing was
        written: the answer alone may be lost."""
        token = rd.server_token(inst)
        if not token:
            return Answer(0, why=f"{inst.name} has no server.token")
        status, got, _ms = self._post(self._url(inst, path, params), {"Authorization": f"Bearer {token}", "X-Lumi-Client": CLIENT_ID},
                                      timeout=WRITE_TIMEOUT_S, body=body)
        return self._answer(status, got)

    @staticmethod
    def _answer(status: int, body: Any) -> Answer:
        if status == 200 and isinstance(body, dict):
            return Answer(status, body)
        detail = body.get("detail") if isinstance(body, dict) else None
        return Answer(status, why=f"HTTP {status}" if status else "unreachable",
                      detail=detail if isinstance(detail, str) else None)

    def picture(self, inst: rd.Instance, path: str, params: Params = (), **bounds: Any) -> tuple[int, bytes, str]:
        """``(200, bytes, media type)``; any other status with no bytes (0: no token or no answer). ``bounds``: ``timeout``
        and ``limit`` of :func:`admin.health.urllib_raw` — a thumbnail's without them."""
        token = rd.server_token(inst)
        if not token:
            return 0, b"", ""
        status, data, media = self._raw(self._url(inst, path, params), {"Authorization": f"Bearer {token}"}, **bounds)
        return (status, data, media) if status == 200 and data else (0 if status == 200 else status, b"", "")

    def file(self, inst: rd.Instance, path: str, params: Params, *, limit: int) -> tuple[Answer, bytes]:
        """v5.10: a file to save, whole or not at all: status 200 with its bytes, else why it isn't here. The instance logs
        it as the panel's."""
        token = rd.server_token(inst)
        if not token:
            return Answer(0, why=f"{inst.name} has no server.token"), b""
        status, data, detail = self._file(self._url(inst, path, params), {"Authorization": f"Bearer {token}", "X-Lumi-Client": CLIENT_ID},
                                          timeout=PICTURE_TIMEOUT_S, limit=limit)
        return Answer(status, why=None if status == 200 else f"HTTP {status}" if status else "unreachable", detail=detail), data
