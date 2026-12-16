"""Small HTTP helper. Retries network failures. Never logs a Census API key."""

from __future__ import annotations

import time
import urllib.error
import urllib.request

USER_AGENT = "cha-public-loader/1.0"


class HttpError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


def get_bytes(url: str, timeout: int = 90, attempts: int = 4) -> bytes:
    """GET a URL. `url` must not contain a secret; callers add Census keys separately."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    last = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            if exc.code and 400 <= exc.code < 500 and exc.code != 429:
                raise HttpError(f"HTTP {exc.code} for {url.split('?')[0]}", exc.code, body) from exc
            last = HttpError(f"HTTP {exc.code} for {url.split('?')[0]}", exc.code, body)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last = HttpError(f"Could not reach {url.split('?')[0]}: {exc}")
        if attempt + 1 < attempts:
            time.sleep(2 ** attempt)
    raise last or HttpError(f"Could not reach {url.split('?')[0]}")


def get_text(url: str, timeout: int = 90) -> str:
    return get_bytes(url, timeout=timeout).decode("utf-8", "replace")
