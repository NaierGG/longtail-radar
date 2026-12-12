"""CoinGecko API client with provenance, on-disk cache and polite rate limiting.

Every value the radar shows can be traced back to one of the responses this module returns:
a `Payload` carries the exact URL that was called, the moment the answer arrived, and whether
it came from the network or from the cache. Nothing else in the project is allowed to build a
number without a `Payload` behind it.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

PUBLIC_BASE = "https://api.coingecko.com/api/v3"
PRO_BASE = "https://pro-api.coingecko.com/api/v3"

#: Pause between two live calls. The public tier from a shared address is throttled hard
#: (one call every ~20s in testing), an Analyst key allows 500 calls a minute.
MIN_INTERVAL = {"none": 21.0, "demo": 6.0, "analyst": 0.15}

USER_AGENT = "longtail-radar/1.0 (+https://github.com/NaierGG/longtail-radar)"


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Payload:
    """One CoinGecko response, with what is needed to audit it."""

    data: object
    url: str
    fetched_at: str
    cached: bool
    status: int = 200

    @property
    def source(self) -> str:
        return "cache" if self.cached else "live"


@dataclass
class Provenance:
    """The ledger of every response this client handed out, in call order."""

    calls: list[dict] = field(default_factory=list)

    def add(self, label: str, payload: Payload) -> None:
        self.calls.append(
            {
                "label": label,
                "url": payload.url,
                "fetched_at": payload.fetched_at,
                "source": payload.source,
                "status": payload.status,
            }
        )

    def as_list(self) -> list[dict]:
        return list(self.calls)


class CoinGeckoError(RuntimeError):
    """A call that could not be completed, with the status the API returned."""

    def __init__(self, message: str, status: int = 0, url: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.url = url


class CoinGecko:
    """Cached, rate-limited access to the endpoints the radar uses.

    `tier` is "none" (public, no key), "demo" (x-cg-demo-api-key) or "analyst"/"pro"
    (x-cg-pro-api-key). Offline mode replays whatever the cache holds and never opens a socket.
    """

    def __init__(
        self,
        api_key: str | None = None,
        tier: str = "none",
        cache_dir: str | Path | None = None,
        offline: bool = False,
        min_interval: float | None = None,
        max_retries: int = 6,
        timeout: float = 45.0,
        ttl: float = 0.0,
    ) -> None:
        self.api_key = (api_key or "").strip() or None
        self.tier = "none" if self.api_key is None else ("demo" if tier == "demo" else "analyst")
        self.base = PRO_BASE if self.tier == "analyst" else PUBLIC_BASE
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.offline = offline
        self.min_interval = MIN_INTERVAL[self.tier] if min_interval is None else min_interval
        self.max_retries = max_retries
        self.timeout = timeout
        self.ttl = ttl
        self.provenance = Provenance()
        self._last_call = 0.0
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ cache

    def _cache_path(self, url: str) -> Path | None:
        if self.cache_dir is None:
            return None
        # The host is not part of the key: a response captured with an Analyst key replays on the
        # public tier (and the other way round), which is what makes a key-less run reproducible.
        key = url
        for base in (PRO_BASE, PUBLIC_BASE):
            key = key.replace(base, "")
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
        return self.cache_dir / f"{digest}.json"

    def _read_cache(self, url: str) -> Payload | None:
        path = self._cache_path(url)
        if path is None or not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if self.ttl and self.ttl > 0:
            try:
                age = time.time() - datetime.fromisoformat(
                    raw["fetched_at"].replace("Z", "+00:00")
                ).timestamp()
            except (KeyError, ValueError):
                age = 0.0
            if age > self.ttl:
                return None
        return Payload(
            data=raw.get("data"),
            url=raw.get("url", url),
            fetched_at=raw.get("fetched_at", "unknown"),
            cached=True,
            status=int(raw.get("status", 200)),
        )

    def _write_cache(self, payload: Payload) -> None:
        path = self._cache_path(payload.url)
        if path is None:
            return
        body = {
            "url": payload.url,
            "fetched_at": payload.fetched_at,
            "status": payload.status,
            "data": payload.data,
        }
        path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")

    # ------------------------------------------------------------------ calls

    def _headers(self) -> dict[str, str]:
        headers = {"accept": "application/json", "user-agent": USER_AGENT}
        if self.api_key:
            if self.tier == "analyst":
                headers["x-cg-pro-api-key"] = self.api_key
            else:
                headers["x-cg-demo-api-key"] = self.api_key
        return headers

    def _throttle(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)

    def get(self, path: str, params: dict | None = None, label: str | None = None) -> Payload:
        """One endpoint, from the cache when it holds an answer, else from the network."""
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = f"{self.base}{path}" + (f"?{query}" if query else "")
        name = label or path

        # Cache first: a run is reproducible when the cache holds the answer, and `refresh()
        # is how the capture tool asks for a new one.
        cached = self._read_cache(url)
        if cached is not None:
            self.provenance.add(name, cached)
            return cached
        if self.offline:
            raise CoinGeckoError(f"offline and no cached answer for {path}", status=0, url=url)

        last_error: CoinGeckoError | None = None
        for attempt in range(self.max_retries):
            self._throttle()
            request = urllib.request.Request(url, headers=self._headers())
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    body = response.read().decode("utf-8")
                    status = response.status
                self._last_call = time.monotonic()
                payload = Payload(
                    data=json.loads(body),
                    url=url,
                    fetched_at=utc_now(),
                    cached=False,
                    status=status,
                )
                self._write_cache(payload)
                self.provenance.add(name, payload)
                return payload
            except urllib.error.HTTPError as error:
                self._last_call = time.monotonic()
                detail = ""
                try:
                    detail = error.read().decode("utf-8")[:200]
                except Exception:  # pragma: no cover - body already consumed
                    pass
                last_error = CoinGeckoError(
                    f"{path} returned HTTP {error.code}: {detail}", status=error.code, url=url
                )
                if error.code in (429, 500, 502, 503, 504):
                    retry_after = error.headers.get("Retry-After") if error.headers else None
                    pause = float(retry_after) if retry_after and retry_after.isdigit() else 15.0 * (attempt + 1)
                    time.sleep(min(pause, 90.0))
                    continue
                break
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                self._last_call = time.monotonic()
                last_error = CoinGeckoError(f"{path} failed: {error}", status=0, url=url)
                time.sleep(min(5.0 * (attempt + 1), 30.0))
                continue

        # The network did not answer: fall back to a stale cached answer rather than nothing,
        # marked as cached so the UI keeps telling the truth about its age.
        stale = self._read_cache(url)
        if stale is not None:
            self.provenance.add(name, stale)
            return stale
        raise last_error or CoinGeckoError(f"{path} failed", url=url)

    def refresh(self, path: str, params: dict | None = None, label: str | None = None) -> Payload:
        """Live call that ignores the cache; used by the capture tool."""
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = f"{self.base}{path}" + (f"?{query}" if query else "")
        path_obj = self._cache_path(url)
        if path_obj is not None and path_obj.exists():
            path_obj.unlink()
        return self.get(path, params, label or path)

    # ------------------------------------------------------------- endpoints

    def coin_list(self) -> Payload:
        """Every coin CoinGecko lists, with its platform addresses (21k rows over the long tail)."""
        return self.get("/coins/list", {"include_platform": "true"}, label="coins/list")

    def markets(
        self,
        category: str | None = None,
        page: int = 1,
        per_page: int = 250,
        vs_currency: str = "usd",
    ) -> Payload:
        params: dict = {
            "vs_currency": vs_currency,
            "order": "market_cap_desc",
            "per_page": per_page,
            "page": page,
            "price_change_percentage": "24h,7d,30d",
            "sparkline": "false",
        }
        if category:
            params["category"] = category
        return self.get(
            "/coins/markets",
            params,
            label=f"coins/markets category={category or 'all'} page={page}",
        )

    def categories(self) -> Payload:
        """The category board: id, market cap, volume, market cap change."""
        return self.get("/coins/categories", label="coins/categories")

    def trending(self) -> Payload:
        return self.get("/search/trending", label="search/trending")

    def coin(self, coin_id: str) -> Payload:
        return self.get(
            f"/coins/{coin_id}",
            {
                "localization": "false",
                "tickers": "false",
                "market_data": "true",
                "community_data": "false",
                "developer_data": "false",
                "sparkline": "false",
            },
            label=f"coins/{coin_id}",
        )
