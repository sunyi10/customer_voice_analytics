from __future__ import annotations

import json
from typing import Any

import requests

from frontend.utils.config import API_BASE_URL


def api_get(path: str, params: dict[str, Any] | None = None, timeout: int = 120) -> dict[str, Any]:
    response = requests.get(f"{API_BASE_URL}{path}", params=params, timeout=timeout)
    response.raise_for_status()
    return response.json()


def api_post(path: str, params: dict[str, Any] | None = None, data: dict[str, Any] | None = None, files: dict[str, Any] | None = None, timeout: int = 120) -> dict[str, Any]:
    response = requests.post(f"{API_BASE_URL}{path}", params=params, data=data, files=files, timeout=timeout)
    response.raise_for_status()
    return response.json()


def sse_stream(path: str, params: dict[str, Any] | None = None, timeout: int = 300):
    try:
        with requests.get(f"{API_BASE_URL}{path}", params=params, stream=True, timeout=(5, timeout)) as response:
            response.raise_for_status()
            for line in response.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data: "):
                    continue
                yield json.loads(line[6:])
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
        return
