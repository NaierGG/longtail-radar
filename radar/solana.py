"""Solana itself, over the public JSON-RPC endpoint: the second opinion on every mint.

CoinGecko's onchain data is the radar's main eye; this module is the cross-check that needs no
API key at all. If the two disagree the row says so, and a disagreement is itself information.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
USER_AGENT = "longtail-radar/1.0"


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class RpcError(RuntimeError):
    pass


class RpcUnavailable(RpcError):
    """This endpoint will not serve this call to us at all: degrade, do not retry."""


@dataclass
class MintAccount:
    mint: str
    supply: float | None
    decimals: int | None
    mint_authority: str | None
    freeze_authority: str | None
    is_initialized: bool | None
    #: "spl-token" or "spl-token-2022": a 2022 mint can carry transfer fees and hooks.
    program: str | None = None

    @property
    def authority_revoked(self) -> bool | None:
        if self.mint_authority is None:
            return None
        return self.mint_authority == ""

    def as_dict(self) -> dict:
        return {
            "mint": self.mint,
            "supply": self.supply,
            "decimals": self.decimals,
            "mint_authority": self.mint_authority or None,
            "freeze_authority": self.freeze_authority or None,
            "is_initialized": self.is_initialized,
            "program": self.program,
        }


@dataclass
class LargestAccounts:
    mint: str
    accounts: int
    top1_share: float | None
    top10_share: float | None

    def as_dict(self) -> dict:
        return {
            "mint": self.mint,
            "accounts": self.accounts,
            "top1_share": self.top1_share,
            "top10_share": self.top10_share,
        }


class Solana:
    """Minimal JSON-RPC client with a disk cache, so a demo run does not depend on RPC latency."""

    def __init__(
        self,
        endpoint: str = DEFAULT_RPC,
        cache_dir: str | Path | None = None,
        ttl: float = 3600.0,
        timeout: float = 20.0,
        min_interval: float = 0.25,
        max_retries: int = 3,
        offline: bool = False,
    ) -> None:
        self.endpoint = endpoint
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.ttl = ttl
        self.timeout = timeout
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.offline = offline
        self._last = 0.0
        self.requests = 0
        self.cache_hits = 0
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ plumbing

    def _cache_path(self, method: str, params: list) -> Path | None:
        if self.cache_dir is None:
            return None
        key = json.dumps([method, params], sort_keys=True)
        digest = __import__("hashlib").sha1(key.encode()).hexdigest()[:20]
        return self.cache_dir / f"{method}-{digest}.json"

    def _read(self, method: str, params: list):
        path = self._cache_path(method, params)
        if path is None or not path.exists():
            return None
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if self.ttl and time.time() - body.get("at", 0) > self.ttl:
            return None
        self.cache_hits += 1
        return body.get("result")

    def _write(self, method: str, params: list, result) -> None:
        path = self._cache_path(method, params)
        if path is None:
            return
        path.write_text(json.dumps({"at": time.time(), "method": method, "result": result}), encoding="utf-8")

    def call(self, method: str, params: list):
        cached = self._read(method, params)
        if cached is not None:
            return cached
        if self.offline:
            raise RpcUnavailable(f"{method}: offline and not in the chain cache")
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        last: Exception | None = None
        for attempt in range(self.max_retries):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            request = urllib.request.Request(
                self.endpoint,
                data=body,
                headers={"content-type": "application/json", "user-agent": USER_AGENT},
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    answer = json.loads(response.read().decode("utf-8"))
                self._last = time.monotonic()
                self.requests += 1
                if "error" in answer:
                    raise RpcError(f"{method}: {answer['error'].get('message', answer['error'])}")
                result = answer.get("result")
                self._write(method, params, result)
                return result
            except urllib.error.HTTPError as error:
                self._last = time.monotonic()
                if error.code == 429:
                    # The public endpoint rate-limits indexed methods hard; retrying spends the
                    # whole budget on a call that is not coming back. The caller degrades instead.
                    raise RpcUnavailable(f"{method} rate-limited by the public RPC (429)") from error
                last = error
                time.sleep(1.5 * (attempt + 1))
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
                self._last = time.monotonic()
                last = error
                time.sleep(1.5 * (attempt + 1))
        raise RpcError(f"{method} failed: {last}")

    # ------------------------------------------------------------------ queries

    def mint_account(self, mint: str) -> MintAccount:
        accounts = self.mint_accounts([mint])
        if mint not in accounts:
            raise RpcError("mint account not found on Solana mainnet")
        return accounts[mint]

    def mint_accounts(self, mints: list[str]) -> dict[str, MintAccount]:
        """Up to 100 mints in one call: getMultipleAccounts, so a screen does not pay per mint."""
        out: dict[str, MintAccount] = {}
        for start in range(0, len(mints), 100):
            batch = mints[start:start + 100]
            result = self.call(
                "getMultipleAccounts",
                [batch, {"encoding": "jsonParsed", "commitment": "confirmed"}],
            )
            values = (result or {}).get("value", []) if isinstance(result, dict) else []
            for mint, value in zip(batch, values):
                if not value:
                    continue
                parsed = value.get("data", {}).get("parsed", {}) if isinstance(value.get("data"), dict) else {}
                info = parsed.get("info", {}) if isinstance(parsed, dict) else {}
                supply = info.get("supply")
                out[mint] = MintAccount(
                    mint=mint,
                    supply=float(supply) / (10 ** int(info.get("decimals", 0))) if supply is not None else None,
                    decimals=int(info["decimals"]) if info.get("decimals") is not None else None,
                    mint_authority=info.get("mintAuthority") or "",
                    freeze_authority=info.get("freezeAuthority") or "",
                    is_initialized=info.get("isInitialized"),
                    program=(value.get("data") or {}).get("program") if isinstance(value.get("data"), dict) else None,
                )
        return out

    def largest_accounts(self, mint: str, supply: float | None = None) -> LargestAccounts:
        result = self.call("getTokenLargestAccounts", [mint, {"commitment": "confirmed"}])
        values = (result or {}).get("value", []) if isinstance(result, dict) else []
        amounts: list[float] = []
        total = 0.0
        for row in values:
            amount = (row.get("uiAmount") or 0.0) if isinstance(row, dict) else 0.0
            amounts.append(float(amount))
            total += float(amount)
        if supply is None:
            try:
                supply = self.mint_account(mint).supply or 0.0
            except RpcError:
                supply = 0.0
        base = supply if supply and supply > 0 else total
        amounts.sort(reverse=True)
        top10 = sum(amounts[:10])
        return LargestAccounts(
            mint=mint,
            accounts=len(values),
            top1_share=(amounts[0] / base * 100.0) if base and amounts else None,
            top10_share=(top10 / base * 100.0) if base and amounts else None,
        )
