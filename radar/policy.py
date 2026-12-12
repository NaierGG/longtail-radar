"""The policy: what the radar screens for, and how a screen becomes a score.

Everything a judge might disagree with is here, in numbers, and loadable from config/policy.json so
a user can retune the gate without touching code. The defaults are what the demo runs on, and every
threshold is stated next to the reason it is where it is.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path


@dataclass(frozen=True)
class Policy:
    # --- universe -----------------------------------------------------------
    #: "Long tail" starts here on CoinGecko's market-cap rank: everything worse ranked is a token
    #: the front page never shows. Rank 300 is roughly 20,600 coins out of CoinGecko's 20,920.
    tail_rank_min: int = 300
    #: Below these a token has no market to screen: a floor for a real, tradeable row.
    min_market_cap_usd: float = 150_000.0
    min_volume_24h_usd: float = 25_000.0
    #: A dollar peg or a wrapped asset is a claim on something else, not a long-tail idea.
    exclude_symbols: tuple[str, ...] = (
        "usdt", "usdc", "usds", "usdc.e", "usdt.e", "dai", "usde", "fdusd", "pyusd", "busd",
        "tusd", "usdd", "usd1", "usdg", "usdy", "usdx", "usd0", "usdg0", "susd", "cusd", "usd+",
        "wsol", "sol", "jitosol", "msol", "bsol", "jsol", "inf", "lst", "hsol", "susde", "susds",
        "wbtc", "weth", "wbeth", "wsteth", "weeth", "jupusd", "usdsol", "solvbtc", "lbtc", "wbtc.e",
        # fiat tokens and custodied claims (see exclude_name_words for the reason)
        "brz", "xsgd", "tgbp", "europ", "xaum", "paxg", "xaut", "syrupusdc", "tbil",
    )
    #: Out of scope, not suspicious: a tokenized equity, ETF, gold or fiat wrapper is custodial by
    #: design, so "ten accounts hold 99% of supply" and "the issuer can mint" describe the product
    #: rather than a red flag. Screening them here keeps the gate's verdicts meaningful.
    exclude_name_words: tuple[str, ...] = (
        "wrapped", "staked", "bridged", "tether", "usd coin", "binance-peg",
        "xstock", "tokenized", "tokenised", "ondo", "pre-ipo", "depositary", "digital gold",
    )
    #: How many mints a run verifies on chain. Each costs two CoinGecko calls and two RPC reads.
    shortlist_size: int = 120

    # --- score weights (renormalised over the terms the data supports) ------
    w_safety: float = 25.0        # authorities, read from two sources
    w_depth: float = 20.0         # how much is actually in the pools
    w_capacity: float = 15.0      # market cap per dollar of pool liquidity
    w_holders: float = 15.0       # how many wallets hold it
    w_authenticity: float = 15.0  # GT score, verified metadata, socials
    w_market: float = 10.0        # turnover that looks like trade, and direction

    #: Depth scale: $10k in pools scores 0, $1M scores 1.
    depth_zero_usd: float = 10_000.0
    depth_full_usd: float = 1_000_000.0
    #: Market cap per dollar of pool reserves: 10x scores 1, 500x scores 0.
    cap_to_reserve_best: float = 10.0
    cap_to_reserve_worst: float = 500.0
    #: Holders: 100 scores 0, 20,000 scores 1.
    holders_zero: float = 100.0
    holders_full: float = 20_000.0
    #: Daily volume over pool reserves: 5x is a busy market, 2 decades either way is not.
    turnover_peak: float = 5.0
    turnover_span: float = 2.0
    #: An order this share of pool reserves costs about 2% in price impact on a constant product
    #: pool, so the biggest position the radar will quote is reserve x this.
    impact_capacity_share: float = 0.01

    # --- risk penalties (subtracted, floors at 0) ---------------------------
    penalty_mint_authority: float = 25.0
    penalty_freeze_authority: float = 15.0
    penalty_top10_high: float = 20.0
    penalty_top10_mid: float = 8.0
    top10_mid: float = 60.0
    top10_high: float = 85.0
    top10_hard: float = 97.0
    penalty_dev_holding: float = 15.0
    dev_holding_high: float = 15.0
    penalty_supply_overhang: float = 12.0
    supply_overhang_multiple: float = 5.0
    penalty_churn: float = 12.0
    churn_multiple: float = 20.0     # 24h volume over market cap; past this it is wash-shaped
    penalty_honeypot: float = 100.0

    #: A live mint authority is normal for an issuer-managed token (a yield token, a wrapped asset
    #: with a bridge program behind it). What is not normal is a live authority over a supply that
    #: a few accounts already hold — that is the rug configuration, and it is what traps a row.
    rug_top10_share: float = 85.0
    rug_holders_below: int = 500

    # --- verdicts -----------------------------------------------------------
    pass_score: float = 68.0
    watch_score: float = 45.0
    #: A token carrying any of these is a TRAP whatever its score.
    hard_flags: tuple[str, ...] = ("rug_setup", "honeypot", "concentration_extreme")

    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path | None) -> "Policy":
        if path is None:
            return cls()
        resolved = Path(path)
        if not resolved.exists():
            return cls()
        data = json.loads(resolved.read_text(encoding="utf-8"))
        known = {f for f in cls.__dataclass_fields__ if f != "extra"}
        tuple_fields = {"exclude_symbols", "exclude_name_words", "hard_flags"}
        kwargs = {k: (tuple(v) if k in tuple_fields else v) for k, v in data.items() if k in known}
        unknown = {k: v for k, v in data.items() if k not in known}
        policy = cls(**kwargs)
        if unknown:
            object.__setattr__(policy, "extra", unknown)
        return policy

    def as_dict(self) -> dict:
        data = asdict(self)
        for key in ("exclude_symbols", "exclude_name_words", "hard_flags"):
            data[key] = list(getattr(self, key))
        return data
