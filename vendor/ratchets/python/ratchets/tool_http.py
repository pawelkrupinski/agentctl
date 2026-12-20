"""HTTP, the one way the Python tools reach the network: a tool takes an `Http` its composition root hands it --
`UrllibHttp()` over the real network, `FakeHttp` in a unit test -- never `urllib` itself.

  http.get(url, headers, timeout) -> the response body as bytes; HttpError for anything but a 2xx answer (a refused connection, a
                                     timeout, a 4xx or 5xx status: the message says which)

A GET only: the tools read an API (the CI runs of a workflow), they write nothing."""
from __future__ import annotations

import urllib.request
from typing import Dict, List, Mapping, Protocol


class HttpError(Exception):
    """The request got no 2xx answer; the message says what happened."""


class Http(Protocol):
    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> bytes: ...


class UrllibHttp:
    """The real network, through urllib."""

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> bytes:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=dict(headers)), timeout=timeout) as response:
                return response.read()
        except Exception as error:  # noqa: BLE001 - every way of not getting an answer is the same HttpError
            raise HttpError(str(error)) from error


class FakeHttp:
    """Canned answers by URL (a body, or an HttpError to raise); every request kept in `requests` as (url, headers)."""

    def __init__(self, answers: Mapping[str, "bytes | HttpError"]) -> None:
        self.answers: Dict[str, "bytes | HttpError"] = dict(answers)
        self.requests: List[tuple[str, Dict[str, str]]] = []

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> bytes:
        self.requests.append((url, dict(headers)))
        answer = self.answers.get(url, HttpError(f"no canned answer for {url}"))
        if isinstance(answer, HttpError):
            raise answer
        return answer
