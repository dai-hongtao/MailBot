from __future__ import annotations

from urllib.parse import urlparse

import requests


_LOCALHOST_NAMES = {"127.0.0.1", "localhost", "::1"}


def request_with_local_bypass(method: str, url: str, **kwargs) -> requests.Response:
    hostname = (urlparse(url).hostname or "").strip().lower()
    if hostname in _LOCALHOST_NAMES:
        with requests.Session() as session:
            session.trust_env = False
            return session.request(method=method, url=url, **kwargs)
    return requests.request(method=method, url=url, **kwargs)
