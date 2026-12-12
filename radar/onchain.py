"""GeckoTerminal's onchain data through the CoinGecko API, merged with the Solana RPC cross-check.

Two sources, one verdict per mint:

  CoinGecko  /onchain/networks/solana/tokens/{address}/info   GT score, holders, mint and freeze
             /onchain/networks/solana/tokens/{address}        pool reserves, FDV, 24h volume
  Solana RPC getAccountInfo, getTokenLargestAccounts          the same authorities, read off chain

Where the two disagree the row keeps both figures and says so. That is the point: a token whose
authority one source calls revoked and the other calls live is a token to walk away from.
"""

from __future__ import annotations

from dataclasses import fields, replace
from typing import Iterable

from .cg import CoinGecko, CoinGeckoError
from .model import ChainFacts
from .solana import RpcError, Solana

REVOKED = "revoked"


def _state(value: str | None) -> str:
    """Three states, not strings: an authority is live, revoked, or we did not read it."""
    if value is None:
        return "unknown"
    return "revoked" if value == REVOKED else "live"


def _pick(a: str | None, b: str | None) -> str | None:
    """Both say live: keep the address rather than the word, since the address is evidence."""
    if a and b and _state(a) == _state(b):
        return b if a == "live" and b != "live" else a
    return a or b


def _float(value) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _authority(value) -> str | None:
    """GeckoTerminal writes "no" for a revoked authority and an address when one is live."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if text.lower() in ("no", "none", "null", ""):
            return REVOKED
        if text.lower() == "yes":
            return "live"
        return text
    return str(value)


def token_info(client: CoinGecko, mint: str) -> ChainFacts:
    """The token-info endpoint: GT score, holder distribution, authorities, deployer holding."""
    try:
        payload = client.get(f"/onchain/networks/solana/tokens/{mint}/info", label=f"onchain info {mint[:6]}")
    except CoinGeckoError as error:
        return ChainFacts(mint=mint, source="coingecko-onchain", error=str(error))
    data = payload.data.get("data") if isinstance(payload.data, dict) else None
    attributes = (data or {}).get("attributes") or {}
    holders = attributes.get("holders") or {}
    distribution = holders.get("distribution_percentage") or {}
    top10 = _float(distribution.get("top_10"))
    return ChainFacts(
        mint=mint,
        source="coingecko-onchain",
        fetched_at=payload.fetched_at,
        mint_authority=_authority(attributes.get("mint_authority")),
        freeze_authority=_authority(attributes.get("freeze_authority")),
        top10_share=top10,
        holders=holders.get("count") if isinstance(holders.get("count"), int) else None,
        gt_score=_float(attributes.get("gt_score")),
        developer_holding=_float(attributes.get("developer_holding_percentage")),
        honeypot=attributes.get("is_honeypot") if isinstance(attributes.get("is_honeypot"), str) else None,
        verified=attributes.get("gt_verified") if isinstance(attributes.get("gt_verified"), bool) else None,
        gt_categories=[c for c in (attributes.get("categories") or []) if isinstance(c, str)][:6],
    )


def token_market(client: CoinGecko, mint: str) -> ChainFacts:
    """The token-data endpoint: pool reserves are the only honest measure of liquidity."""
    try:
        payload = client.get(f"/onchain/networks/solana/tokens/{mint}", label=f"onchain data {mint[:6]}")
    except CoinGeckoError as error:
        return ChainFacts(mint=mint, source="coingecko-onchain", error=str(error))
    data = payload.data.get("data") if isinstance(payload.data, dict) else None
    attributes = (data or {}).get("attributes") or {}
    volume = attributes.get("volume_usd") or {}
    decimals = attributes.get("decimals")
    raw_supply = _float(attributes.get("total_supply"))
    supply = None
    if raw_supply is not None and isinstance(decimals, int) and 0 <= decimals <= 24:
        # total_supply arrives in base units; the chain reports human units, so agree the units
        # here rather than reporting a 10^decimals "drift" later.
        supply = raw_supply / (10 ** decimals)
    return ChainFacts(
        mint=mint,
        source="coingecko-onchain",
        fetched_at=payload.fetched_at,
        reserve_usd=_float(attributes.get("total_reserve_in_usd")),
        supply=supply,
        decimals=decimals if isinstance(decimals, int) else None,
        price_onchain=_float(attributes.get("price_usd")),
        fdv_onchain=_float(attributes.get("fdv_usd")),
        volume_24h_onchain=_float(volume.get("h24") if isinstance(volume, dict) else None),
    )


def rpc_facts(rpc: Solana, mint: str, account=None) -> ChainFacts:
    """What the chain itself says: supply, decimals, both authorities, largest token accounts."""
    if account is None:
        try:
            account = rpc.mint_account(mint)
        except RpcError as error:
            return ChainFacts(mint=mint, source="solana-rpc", error=str(error))
    facts = ChainFacts(
        mint=mint,
        source="solana-rpc",
        supply=account.supply,
        decimals=account.decimals,
        # jsonParsed writes null for an authority that was revoked; we read the account, so the
        # null here means "gone", not "unknown".
        mint_authority=REVOKED if not account.mint_authority else account.mint_authority,
        freeze_authority=REVOKED if not account.freeze_authority else account.freeze_authority,
    )
    try:
        largest = rpc.largest_accounts(mint, supply=account.supply)
        facts.top1_share = largest.top1_share
        facts.top10_share = largest.top10_share
        facts.accounts = largest.accounts
    except RpcError:
        # Largest-account reads are an indexed method the free endpoint throttles; CoinGecko's
        # holder distribution already covers the same question, so this is a miss, not a failure.
        pass
    if account.program and "2022" in account.program:
        facts.checks.append("Token-2022 mint: transfer fees or hooks are possible on transfers")
    return facts


def _gap_fill(primary: ChainFacts, secondary: ChainFacts) -> dict:
    """Every field the primary source did not answer, taken from the secondary one."""
    filled: dict = {}
    for f in fields(primary):
        if f.name in ("checks", "error", "mint", "source"):
            continue
        mine = getattr(primary, f.name)
        theirs = getattr(secondary, f.name, None)
        if mine in (None, [], {}) and theirs not in (None, [], {}):
            filled[f.name] = theirs
    return filled


def merge(primary: ChainFacts, secondary: ChainFacts) -> ChainFacts:
    """Fill `primary` from `secondary`, flagging a genuine disagreement between the two."""
    if primary.error and not secondary.error:
        merged = replace(secondary, checks=list(secondary.checks))
        merged.checks.append(f"{primary.source} had no answer ({primary.error}); {secondary.source} used")
        return merged
    if secondary.error:
        primary.checks = list(primary.checks) + [f"{secondary.source} cross-check failed: {secondary.error}"]
        return primary

    checks = list(primary.checks)
    if _state(primary.mint_authority) != _state(secondary.mint_authority) and "unknown" not in (
        _state(primary.mint_authority), _state(secondary.mint_authority)
    ):
        checks.append(
            f"mint-authority disagreement: {primary.source} says {_state(primary.mint_authority)}, "
            f"{secondary.source} says {_state(secondary.mint_authority)} — read as live"
        )
        primary.mint_authority = "live"
    else:
        primary.mint_authority = _pick(primary.mint_authority, secondary.mint_authority)
    if _state(primary.freeze_authority) != _state(secondary.freeze_authority) and "unknown" not in (
        _state(primary.freeze_authority), _state(secondary.freeze_authority)
    ):
        checks.append(
            f"freeze-authority disagreement: {primary.source} says {_state(primary.freeze_authority)}, "
            f"{secondary.source} says {_state(secondary.freeze_authority)} — read as live"
        )
        primary.freeze_authority = "live"
    else:
        primary.freeze_authority = _pick(primary.freeze_authority, secondary.freeze_authority)

    filled = _gap_fill(primary, secondary)
    merged = replace(primary, checks=checks, **filled)
    if merged.supply and secondary.supply:
        drift = abs(merged.supply - secondary.supply) / secondary.supply
        if drift > 0.02:
            merged.checks.append(
                f"supply drift {drift * 100:.1f}% between CoinGecko ({merged.supply:,.0f}) and the chain "
                f"({secondary.supply:,.0f}) at read time"
            )
    return merged


def verify(
    client: CoinGecko | None,
    rpc: Solana | None,
    mints: Iterable[str],
    use_onchain_api: bool = True,
) -> dict[str, ChainFacts]:
    """Every shortlisted mint, checked by both sources as far as each is available."""
    out: dict[str, ChainFacts] = {}
    wanted = [m for m in mints if m]
    accounts: dict = {}
    if rpc is not None and wanted:
        try:
            accounts = rpc.mint_accounts(wanted)
        except RpcError:
            accounts = {}
    for mint in wanted:
        if client is not None and use_onchain_api:
            merged = merge(token_info(client, mint), token_market(client, mint))
        else:
            merged = ChainFacts(mint=mint, source="none", error="onchain API not used in this run")
        if rpc is not None:
            merged = merge(merged, rpc_facts(rpc, mint, accounts.get(mint)))
        out[mint] = merged
    return out
