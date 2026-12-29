"""JSON transport for an explicitly configured model server."""
from __future__ import annotations

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Endpoint:
    def __init__(self, base_url, model, *, timeout=300, key_env="NCE_API_KEY"):
        parts = urlsplit(base_url)
        if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username
                or parts.query or parts.fragment or not model.strip()):
            raise ValueError("Specify an HTTP(S) API base URL and a model name")
        self.base = base_url.rstrip("/")
        self.model = model
        self.key_env = key_env
        self.timeout = timeout

    def post(self, route, **params):
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        key = os.environ.get(self.key_env)
        if key:
            headers["Authorization"] = "Bearer " + key
        data = json.dumps({"model": self.model, **params}, ensure_ascii=False).encode()
        req = Request(self.base + "/" + route, data=data, headers=headers, method="POST")
        try:
            with build_opener(_NoRedirect()).open(req, timeout=self.timeout) as f:
                result = json.load(f)
        except HTTPError as exc:
            raise ValueError(f"Model server returned HTTP {exc.code} on {route}") from None
        except (URLError, OSError) as exc:
            raise ValueError(f"Model connection failed on {route} ({type(exc).__name__})") from None
        try:
            choice = result["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ValueError("Model output was truncated. Increase --max-tokens.")
            return choice
        except (IndexError, TypeError, KeyError, AttributeError):
            raise ValueError(f"Expected a completion choice from {route}") from None
