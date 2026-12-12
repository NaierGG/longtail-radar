"""The model: the Solana long tail in, a gate you can act on out.

What this model is, and what it refuses to be.

The first version of this file fitted "fair value" out of the tail: market cap against pool
liquidity, market cap against volume. Both anchors were tested against the tail's own data and
both failed (`python -m radar research` prints the numbers: R² 0.07 and 0.55, the second only
because small caps always trade more than large ones — a size effect, not a valuation). A number
that says "$POPPY is worth 13x its cap" would have been invented, and the track's one rule is that
numbers are not invented. So the radar does not claim fair value.

What the tail's data does support, strongly, is the question a person actually asks before
touching a token nobody covers:

    1. Can it be rugged?      mint authority, freeze authority, honeypot, top-10 concentration,
                              the deployer's own bag — read twice, from CoinGecko and from Solana
    2. Can I get out?         pool reserves, reserves against market cap, days of trading the
                              pool holds, and the size an order can be without moving price 2%
    3. Is it a real market?   holders, GT score, verified metadata, turnover that looks like trade
                              rather than wash, and how it has moved

Those become one score, a verdict, and two numbers a trader can use: the largest position that
costs 2% in price impact, and how many days of the pool's own volume that position is.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from .policy import Policy

LOG10 = math.log(10)


def clamp(x: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, x))


def log10(x: float) -> float:
    return math.log(max(x, 1e-12)) / LOG10


def quantile(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    at = clamp(q, 0.0, 1.0) * (len(sorted_values) - 1)
    lo, hi = math.floor(at), math.ceil(at)
    if lo == hi:
        return sorted_values[lo]
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (at - lo)


def median(values: Iterable[float]) -> float:
    rows = sorted(values)
    return quantile(rows, 0.5) if rows else 0.0


def mad(values: list[float]) -> float:
    if not values:
        return 0.0
    m = median(values)
    return median([abs(v - m) for v in values]) or 0.0


# --------------------------------------------------------------------------- universe


@dataclass
class Token:
    """One eligible CoinGecko token, its market row, and the mint CoinGecko says it lives at."""

    coin_id: str
    symbol: str
    name: str
    mint: str | None
    price: float | None
    market_cap: float
    volume_24h: float
    fdv: float | None
    rank: int | None
    change_24h: float | None
    change_7d: float | None
    change_30d: float | None
    ath: float | None
    ath_change: float | None
    ath_date: str | None
    atl_date: str | None
    circulating: float | None
    total_supply: float | None
    image: str | None
    last_updated: str | None
    category: str

    @property
    def churn(self) -> float | None:
        if not self.market_cap:
            return None
        return self.volume_24h / self.market_cap

    @property
    def overhang(self) -> float | None:
        if not self.market_cap or not self.fdv:
            return None
        return self.fdv / self.market_cap


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def token_from_row(row: dict, mint: str | None, category: str) -> Token | None:
    mcap = _num(row.get("market_cap"))
    volume = _num(row.get("total_volume"))
    if not mcap or mcap <= 0 or volume is None:
        return None
    return Token(
        coin_id=str(row.get("id")),
        symbol=str(row.get("symbol", "")).upper(),
        name=str(row.get("name", "")),
        mint=mint,
        price=_num(row.get("current_price")),
        market_cap=mcap,
        volume_24h=max(0.0, volume),
        fdv=_num(row.get("fully_diluted_valuation")),
        rank=int(row["market_cap_rank"]) if isinstance(row.get("market_cap_rank"), int) else None,
        change_24h=_num(row.get("price_change_percentage_24h_in_currency")),
        change_7d=_num(row.get("price_change_percentage_7d_in_currency")),
        change_30d=_num(row.get("price_change_percentage_30d_in_currency")),
        ath=_num(row.get("ath")),
        ath_change=_num(row.get("ath_change_percentage")),
        ath_date=row.get("ath_date") if isinstance(row.get("ath_date"), str) else None,
        atl_date=row.get("atl_date") if isinstance(row.get("atl_date"), str) else None,
        circulating=_num(row.get("circulating_supply")),
        total_supply=_num(row.get("total_supply")),
        image=row.get("image") if isinstance(row.get("image"), str) else None,
        last_updated=row.get("last_updated") if isinstance(row.get("last_updated"), str) else None,
        category=category,
    )


@dataclass
class Excluded:
    reason: str
    examples: list[str] = field(default_factory=list)
    count: int = 0

    def add(self, symbol: str) -> None:
        self.count += 1
        if len(self.examples) < 3:
            self.examples.append(symbol)


def is_pegged(row: dict, policy: Policy) -> bool:
    symbol = str(row.get("symbol", "")).lower()
    name = str(row.get("name", "")).lower()
    if symbol in policy.exclude_symbols:
        return True
    if any(word in name for word in policy.exclude_name_words):
        return True
    price = _num(row.get("current_price"))
    if price is not None and abs(price - 1.0) <= 0.03 and _num(row.get("circulating_supply")):
        return True
    return False


def build_universe(
    rows: list[dict],
    platforms: dict[str, str | None],
    policy: Policy,
) -> tuple[list[Token], list[Excluded]]:
    """Every eligible Solana token, and the reasons the rest were set aside."""
    excluded: dict[str, Excluded] = {}
    kept: dict[str, Token] = {}

    def drop(reason: str, symbol: str) -> None:
        excluded.setdefault(reason, Excluded(reason)).add(symbol)

    for row in rows:
        coin_id = str(row.get("id", ""))
        symbol = str(row.get("symbol", "")).lower()
        mint = platforms.get(coin_id)
        mcap = _num(row.get("market_cap")) or 0.0
        volume = _num(row.get("total_volume")) or 0.0
        if not mint:
            drop("no Solana mint on CoinGecko's coin list", symbol)
            continue
        if is_pegged(row, policy):
            drop("a dollar peg or a wrapped asset, not an idea", symbol)
            continue
        if mcap < policy.min_market_cap_usd:
            drop(f"market cap under ${policy.min_market_cap_usd:,.0f}", symbol)
            continue
        if volume < policy.min_volume_24h_usd:
            drop(f"24h volume under ${policy.min_volume_24h_usd:,.0f}", symbol)
            continue
        token = token_from_row(row, mint, str(row.get("category") or "solana"))
        if token is None:
            drop("no usable market row", symbol)
            continue
        # A ticker can be listed twice; the row with the deeper market is the one that counts.
        prior = kept.get(token.symbol)
        if prior is None or token.market_cap > prior.market_cap:
            if prior is not None:
                drop("duplicate ticker, thinner market", prior.coin_id)
            kept[token.symbol] = token
        else:
            drop("duplicate ticker, thinner market", token.coin_id)

    tokens = sorted(kept.values(), key=lambda t: -t.market_cap)
    return tokens, sorted(excluded.values(), key=lambda e: -e.count)


# --------------------------------------------------------------------------- on-chain


@dataclass
class ChainFacts:
    """What the chain and GeckoTerminal say about one mint. Every field is optional.

    An authority is `None` when unknown, `"revoked"` when the chain (or CoinGecko) says the
    authority is gone, and the address when it is still live. Keeping those three states apart is
    the difference between "cannot be printed" and "we did not look".
    """

    mint: str
    source: str = "solana-rpc"
    fetched_at: str | None = None
    supply: float | None = None
    decimals: int | None = None
    mint_authority: str | None = None
    freeze_authority: str | None = None
    top1_share: float | None = None
    top10_share: float | None = None
    accounts: int | None = None
    #: Filled when an Analyst API key adds GeckoTerminal's token info.
    gt_score: float | None = None
    gt_categories: list[str] = field(default_factory=list)
    holders: int | None = None
    reserve_usd: float | None = None
    developer_holding: float | None = None
    honeypot: str | None = None
    verified: bool | None = None
    has_social: bool | None = None
    price_onchain: float | None = None
    fdv_onchain: float | None = None
    volume_24h_onchain: float | None = None
    #: The chain's own read of the same facts, kept beside CoinGecko's.
    rpc_top10_share: float | None = None
    rpc_accounts: int | None = None
    #: Disagreements and caveats, printed with the row.
    checks: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and (self.supply is not None or self.reserve_usd is not None)

    @property
    def mint_live(self) -> bool:
        return bool(self.mint_authority) and self.mint_authority != "revoked"

    @property
    def freeze_live(self) -> bool:
        return bool(self.freeze_authority) and self.freeze_authority != "revoked"

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}


# --------------------------------------------------------------------------- scoring


@dataclass
class Flag:
    code: str
    text: str
    severity: str  # "hard" | "risk" | "info"

    def as_dict(self) -> dict:
        return {"code": self.code, "text": self.text, "severity": self.severity}


@dataclass
class Scored:
    rank: int
    token: Token
    score: float | None
    verdict: str
    terms: dict[str, float | None]
    weights_used: dict[str, float]
    penalties: float
    flags: list[Flag]
    chain: ChainFacts | None
    capacity_usd: float | None = None
    cover_days: float | None = None
    cap_to_reserve: float | None = None


def _depth_term(chain: ChainFacts | None, policy: Policy) -> float | None:
    if chain is None or chain.reserve_usd is None:
        return None
    return clamp(
        log10(chain.reserve_usd / policy.depth_zero_usd) / log10(policy.depth_full_usd / policy.depth_zero_usd),
        0.0,
        1.0,
    )


def _capacity_term(cap_to_reserve: float | None, policy: Policy) -> float | None:
    """Market cap per dollar of pool liquidity: the lower, the more room to get in and out."""
    if cap_to_reserve is None:
        return None
    return clamp(1 - log10(cap_to_reserve / policy.cap_to_reserve_best) / log10(
        policy.cap_to_reserve_worst / policy.cap_to_reserve_best
    ), 0.0, 1.0)


def _holders_term(chain: ChainFacts | None, policy: Policy) -> float | None:
    if chain is None or chain.holders is None:
        return None
    return clamp(
        log10(chain.holders / policy.holders_zero) / log10(policy.holders_full / policy.holders_zero), 0.0, 1.0
    )


def _authenticity_term(chain: ChainFacts | None) -> float | None:
    if chain is None:
        return None
    pieces: list[float] = []
    if chain.gt_score is not None:
        pieces.append(clamp(chain.gt_score / 100.0, 0.0, 1.0))
    if chain.verified is not None:
        pieces.append(1.0 if chain.verified else 0.0)
    if chain.has_social is not None:
        pieces.append(1.0 if chain.has_social else 0.0)
    if not pieces:
        return None
    return sum(pieces) / len(pieces)


def _market_term(token: Token, chain: ChainFacts | None, policy: Policy) -> float | None:
    """A live market, not a wash-trade shell: volume against the pool it actually trades in."""
    pieces: list[float] = []
    if chain is not None and chain.reserve_usd and chain.volume_24h_onchain:
        turnover = chain.volume_24h_onchain / chain.reserve_usd
        pieces.append(clamp(1 - abs(log10(turnover / policy.turnover_peak)) / policy.turnover_span, 0.0, 1.0))
    elif token.churn is not None:
        pieces.append(clamp(1 - abs(log10(token.churn / 0.05)) / 2.0, 0.0, 1.0))
    if token.change_7d is not None:
        pieces.append(clamp((token.change_7d + 50) / 100.0, 0.0, 1.0))
    if not pieces:
        return None
    return sum(pieces) / len(pieces)


def _safety_term(chain: ChainFacts | None) -> float | None:
    if chain is None or chain.error is not None:
        return None
    if chain.mint_live or chain.freeze_live:
        return 0.0
    if chain.mint_authority is None or chain.freeze_authority is None:
        return 0.5
    return 1.0


def is_screened(chain: ChainFacts | None) -> bool:
    """A row is screened when at least one source actually answered for its mint."""
    return chain is not None and chain.error is None and (
        chain.reserve_usd is not None or chain.mint_authority is not None or chain.supply is not None
    )


def score_token(
    token: Token,
    policy: Policy,
    chain: ChainFacts | None,
) -> Scored:
    if not is_screened(chain):
        # Not a result: the gate has nothing to say about a token nobody verified. It keeps a
        # market-only preview so the queue can be ordered, and no verdict at all.
        return Scored(
            rank=0,
            token=token,
            score=None,
            verdict="UNVERIFIED",
            terms={"market": _market_term(token, None, policy)},
            weights_used={},
            penalties=0.0,
            flags=[Flag("unverified", "not screened yet: outside this run's verification budget "
                                      "or no source answered for the mint", "info")],
            chain=chain,
            cap_to_reserve=None,
        )
    reserve = chain.reserve_usd if chain else None
    cap_to_reserve = (token.market_cap / reserve) if (reserve and reserve > 0) else None
    capacity_usd = (reserve * policy.impact_capacity_share) if reserve else None
    daily_onchain = chain.volume_24h_onchain if chain and chain.volume_24h_onchain else token.volume_24h
    cover_days = (reserve / daily_onchain) if (reserve and daily_onchain) else None

    terms: dict[str, float | None] = {
        "safety": _safety_term(chain),
        "depth": _depth_term(chain, policy),
        "capacity": _capacity_term(cap_to_reserve, policy),
        "holders": _holders_term(chain, policy),
        "authenticity": _authenticity_term(chain),
        "market": _market_term(token, chain, policy),
    }
    weights = {
        "safety": policy.w_safety,
        "depth": policy.w_depth,
        "capacity": policy.w_capacity,
        "holders": policy.w_holders,
        "authenticity": policy.w_authenticity,
        "market": policy.w_market,
    }
    used = {k: w for k, w in weights.items() if terms[k] is not None}
    total_weight = sum(used.values()) or 1.0
    base = sum((terms[k] or 0.0) * w for k, w in used.items()) / total_weight * 100.0

    flags: list[Flag] = []
    penalties = 0.0

    def penalise(amount: float, code: str, text: str, severity: str = "risk") -> None:
        nonlocal penalties
        penalties += amount
        flags.append(Flag(code, text, severity))

    if chain is not None and chain.error is None:
        if chain.mint_live:
            penalise(policy.penalty_mint_authority, "mint_authority_live",
                     "mint authority is still live: the deployer can print more supply")
            concentrated = chain.top10_share is not None and chain.top10_share >= policy.rug_top10_share
            thin_holders = chain.holders is not None and chain.holders < policy.rug_holders_below
            if concentrated or thin_holders:
                reason = (
                    f"{chain.top10_share:.0f}% of supply sits in 10 accounts" if concentrated
                    else f"only {chain.holders:,} holders"
                )
                penalise(25.0, "rug_setup",
                         f"a live mint authority over supply held by few wallets ({reason})", "hard")
        if chain.freeze_live:
            penalise(policy.penalty_freeze_authority, "freeze_authority_live",
                     "freeze authority is still live: holders' token accounts can be frozen", "risk")
        if chain.top10_share is not None:
            if chain.top10_share >= policy.top10_hard:
                penalise(policy.penalty_top10_high, "concentration_extreme",
                         f"the top 10 token accounts hold {chain.top10_share:.0f}% of supply", "hard")
            elif chain.top10_share >= policy.top10_high:
                penalise(policy.penalty_top10_high, "concentration_high",
                         f"the top 10 token accounts hold {chain.top10_share:.0f}% of supply")
            elif chain.top10_share >= policy.top10_mid:
                penalise(policy.penalty_top10_mid, "concentration_mid",
                         f"the top 10 token accounts hold {chain.top10_share:.0f}% of supply")
        if chain.developer_holding is not None and chain.developer_holding >= policy.dev_holding_high:
            penalise(policy.penalty_dev_holding, "developer_holding",
                     f"the deployer still holds {chain.developer_holding:.1f}% of supply")
        if chain.honeypot and chain.honeypot.lower() == "yes":
            penalise(policy.penalty_honeypot, "honeypot",
                     "GeckoTerminal flags this token as a honeypot", "hard")
        if chain.holders is not None and chain.holders < 500:
            flags.append(Flag("few_holders", f"only {chain.holders:,} holders", "risk"))
        for check in chain.checks:
            flags.append(Flag("cross_check", check, "info" if "drift" in check else "risk"))
    elif chain is not None and chain.error:
        flags.append(Flag("chain_unverified", f"on-chain check failed: {chain.error}", "info"))

    overhang = token.overhang
    if overhang is not None and overhang >= policy.supply_overhang_multiple:
        penalise(policy.penalty_supply_overhang, "supply_overhang",
                 f"FDV is {overhang:.1f}x the circulating market cap")
    churn = token.churn
    if churn is not None and churn >= policy.churn_multiple:
        penalise(policy.penalty_churn, "churn", f"24h volume is {churn:.1f}x the market cap: wash-trade shaped")
    if token.change_30d is not None and token.change_30d <= -80:
        penalise(8.0, "collapse", f"down {abs(token.change_30d):.0f}% in 30 days")
    if cap_to_reserve is not None and cap_to_reserve >= policy.cap_to_reserve_worst:
        penalise(10.0, "thin_pool",
                 f"market cap is {cap_to_reserve:,.0f}x the pool reserves: the exit is the pool")

    score = clamp(base - penalties, 0.0, 100.0)
    hard = [f for f in flags if f.severity == "hard" and f.code in policy.hard_flags]
    if hard:
        verdict = "TRAP"
    elif score >= policy.pass_score:
        verdict = "PASS"
    elif score >= policy.watch_score:
        verdict = "WATCH"
    else:
        verdict = "THIN"
    return Scored(
        rank=0,
        token=token,
        score=round(score, 1),
        verdict=verdict,
        terms={k: (None if v is None else round(v, 3)) for k, v in terms.items()},
        weights_used=used,
        penalties=round(penalties, 1),
        flags=flags,
        chain=chain,
        capacity_usd=capacity_usd,
        cover_days=cover_days,
        cap_to_reserve=cap_to_reserve,
    )


VERDICT_ORDER = {"PASS": 0, "WATCH": 1, "THIN": 2, "TRAP": 3, "UNVERIFIED": 4}


def tail_of(tokens: list[Token], policy: Policy) -> list[Token]:
    return [t for t in tokens if t.rank is None or t.rank >= policy.tail_rank_min]


def screen(
    tokens: list[Token],
    policy: Policy,
    chain_facts: dict[str, ChainFacts],
) -> list[Scored]:
    """Score the long tail with whatever is verified, then order it: passes first, traps last."""
    scored = [score_token(t, policy, chain_facts.get(t.mint or "")) for t in tail_of(tokens, policy)]
    scored.sort(key=lambda s: (VERDICT_ORDER.get(s.verdict, 9), -(s.score or 0.0), -s.token.market_cap,
                               s.token.symbol))
    for i, row in enumerate(scored, start=1):
        row.rank = i
    return scored


def shortlist_mints(tokens: list[Token], policy: Policy) -> list[str]:
    """Which mints are worth spending verification calls on: the tail, biggest markets first.

    Market-cap order rather than score order, deliberately: the gate's own score needs verified
    facts, so choosing by score would mean verifying only what already looks verified.
    """
    tail = sorted(tail_of(tokens, policy), key=lambda t: -t.market_cap)
    return [t.mint for t in tail[: policy.shortlist_size] if t.mint]


# --------------------------------------------------------------------------- report


def distribution(rows: list[Scored]) -> dict:
    """The screened tail's own spread, so a figure on the page can be read against its peers."""
    rows = [r for r in rows if r.score is not None]
    def stats(values: list[float]) -> dict | None:
        if len(values) < 5:
            return None
        values = sorted(values)
        return {
            "n": len(values),
            "p10": round(quantile(values, 0.10), 2),
            "median": round(quantile(values, 0.5), 2),
            "p90": round(quantile(values, 0.90), 2),
        }

    return {
        "reserve_usd": stats([r.chain.reserve_usd for r in rows if r.chain and r.chain.reserve_usd]),
        "cap_to_reserve": stats([r.cap_to_reserve for r in rows if r.cap_to_reserve]),
        "holders": stats([float(r.chain.holders) for r in rows if r.chain and r.chain.holders]),
        "top10_share": stats([r.chain.top10_share for r in rows if r.chain and r.chain.top10_share is not None]),
        "volume_24h": stats([r.token.volume_24h for r in rows]),
        "market_cap": stats([r.token.market_cap for r in rows]),
    }


def row_payload(scored: Scored, sources: dict[str, str]) -> dict:
    token = scored.token
    chain = scored.chain
    return {
        "rank": scored.rank,
        "coin_id": token.coin_id,
        "symbol": token.symbol,
        "name": token.name,
        "mint": token.mint,
        "image": token.image,
        "price": token.price,
        "market_cap": round(token.market_cap),
        "volume_24h": round(token.volume_24h),
        "fdv": round(token.fdv) if token.fdv else None,
        "market_cap_rank": token.rank,
        "churn": round(token.churn, 4) if token.churn is not None else None,
        "change_24h": token.change_24h,
        "change_7d": token.change_7d,
        "change_30d": token.change_30d,
        "ath_change": token.ath_change,
        "ath_date": token.ath_date,
        "score": scored.score,
        "verdict": scored.verdict,
        "terms": scored.terms,
        "penalties": scored.penalties,
        "capacity_usd": round(scored.capacity_usd) if scored.capacity_usd else None,
        "cover_days": round(scored.cover_days, 2) if scored.cover_days is not None else None,
        "cap_to_reserve": round(scored.cap_to_reserve, 1) if scored.cap_to_reserve else None,
        "flags": [f.as_dict() for f in scored.flags],
        "onchain": {
            "mint_authority": chain.mint_authority if chain else None,
            "freeze_authority": chain.freeze_authority if chain else None,
            "top10_share": round(chain.top10_share, 2) if chain and chain.top10_share is not None else None,
            "top1_share": round(chain.top1_share, 2) if chain and chain.top1_share is not None else None,
            "holders": chain.holders if chain else None,
            "gt_score": round(chain.gt_score, 1) if chain and chain.gt_score is not None else None,
            "reserve_usd": round(chain.reserve_usd) if chain and chain.reserve_usd is not None else None,
            "developer_holding": chain.developer_holding if chain else None,
            "verified": chain.verified if chain else None,
            "supply": chain.supply if chain else None,
            "decimals": chain.decimals if chain else None,
            "fetched_at": chain.fetched_at if chain else None,
            "checks": chain.checks if chain else [],
            "error": chain.error if chain else None,
        },
        "sources": {
            "market": sources.get("markets", "coins/markets"),
            "mint": sources.get("coin_list", "coins/list"),
            "chain": (chain.source if chain else None),
        },
        "links": {
            "coingecko": f"https://www.coingecko.com/en/coins/{token.coin_id}",
            "geckoterminal": f"https://www.geckoterminal.com/solana/tokens/{token.mint}",
            "solscan": f"https://solscan.io/token/{token.mint}",
        },
    }
