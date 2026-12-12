"""The brief: the agent's own writing, in Markdown, with every figure carrying its source line.

No model writes these numbers and no model writes this prose. Both come from the same policy and
the same responses, so the brief is a view of the data, not an interpretation of it.
"""

from __future__ import annotations

from datetime import datetime


def money(value: float | None) -> str:
    if value is None:
        return "—"
    if value >= 1_000_000_000:
        return f"${value / 1e9:.2f}B"
    if value >= 1_000_000:
        return f"${value / 1e6:.2f}M"
    if value >= 1_000:
        return f"${value / 1e3:.0f}k"
    return f"${value:,.0f}"


def pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value:+.{digits}f}%"


def times(value: float | None, digits: int = 0) -> str:
    if value is None:
        return "—"
    return f"{value:,.{digits}f}x"


def authority(value: str | None) -> str:
    if value is None:
        return "unread"
    if value == "revoked":
        return "revoked"
    return "LIVE"


def row_block(row: dict) -> str:
    onchain = row.get("onchain") or {}
    lines = [
        f"**${row['symbol']}** — score {row['score']:.0f}, {row['verdict']}"
        + (f" · {row['name']}" if row["name"].lower() != row["symbol"].lower() else ""),
        f"- {money(row['market_cap'])} market cap, {money(row['volume_24h'])} traded in 24h, "
        f"rank {row['market_cap_rank'] or 'unranked'} · 24h {pct(row['change_24h'])}, 7d {pct(row['change_7d'])}",
        f"- pools hold {money(onchain.get('reserve_usd'))} against that cap ({times(row.get('cap_to_reserve'))} cap per "
        f"dollar of liquidity); about {row['cover_days']:.1f} days of its own trading volume sits in the pool"
        if row.get("cover_days") is not None else
        f"- pools hold {money(onchain.get('reserve_usd'))} against that cap ({times(row.get('cap_to_reserve'))} cap per "
        f"dollar of liquidity)",
    ]
    if row.get("capacity_usd"):
        lines.append(
            f"- a position of about **{money(row['capacity_usd'])}** is what the pool absorbs for ~2% price impact"
        )
    holders = onchain.get("holders")
    lines.append(
        f"- {holders:,} holders · top 10 accounts {onchain['top10_share']:.0f}% · GT score "
        f"{onchain['gt_score'] if onchain.get('gt_score') is not None else '—'}"
        if holders and onchain.get("top10_share") is not None
        else f"- holders {holders or '—'} · top 10 accounts "
             f"{onchain['top10_share'] if onchain.get('top10_share') is not None else '—'}%"
    )
    lines.append(
        f"- mint authority {authority(onchain.get('mint_authority'))}, freeze authority "
        f"{authority(onchain.get('freeze_authority'))} — read from CoinGecko and from Solana RPC"
    )
    risks = [f["text"] for f in row.get("flags", []) if f["severity"] in ("risk", "hard")]
    if risks:
        lines.append(f"- watch: {'; '.join(risks)}")
    lines.append(f"- mint `{row['mint']}` · {row['links']['geckoterminal']}")
    return "\n".join(lines)


def render(report: dict) -> str:
    rows = report["rows"]
    universe = report["universe"]
    model = report["model"]
    changes = report.get("changes") or {}
    verdicts = model.get("verdicts", {})
    distribution = model.get("distribution", {})
    generated = datetime.fromisoformat(report["finished_at"].replace("Z", "+00:00"))

    passed = [r for r in rows if r["verdict"] == "PASS"][:5]
    watching = [r for r in rows if r["verdict"] == "WATCH"][:3]
    traps = [r for r in rows if r["verdict"] == "TRAP"][:5]

    out: list[str] = []
    out.append(f"# LongTail Radar — Solana, {generated:%Y-%m-%d %H:%M} UTC")
    out.append("")
    out.append(
        f"Screened **{universe['tokens']:,}** Solana tokens from CoinGecko's `solana-ecosystem` and "
        f"`solana-meme-coins` boards. **{universe['tail']:,}** sit in the long tail (market-cap rank "
        f"≥ {model['policy']['tail_rank_min']} or unranked). **{universe['verified']}** of them were "
        f"verified on chain — GeckoTerminal token info and pool reserves through CoinGecko, then the "
        f"mint and its largest accounts through Solana RPC"
        + (
            f", with {universe['cross_check_disagreements']} disagreement"
            f"{'' if universe['cross_check_disagreements'] == 1 else 's'} between the two"
            if universe.get("cross_check_disagreements")
            else ""
        )
        + "."
    )
    out.append("")
    out.append(
        f"Gate: **{verdicts.get('PASS', 0)} pass** · {verdicts.get('WATCH', 0)} watch · "
        f"{verdicts.get('THIN', 0)} too thin · **{verdicts.get('TRAP', 0)} traps** "
        f"(run mode: {report['mode']})."
    )
    out.append("")

    out.append("## Passed the gate")
    out.append("")
    if passed:
        for row in passed:
            out.append(row_block(row))
            out.append("")
    else:
        out.append("Nothing passed at this policy. An empty board is a result: the tail is thin, "
                   "concentrated, or not verified enough to trust this week.")
        out.append("")
    if watching:
        out.append("### Next in line")
        out.append("")
        for row in watching:
            onchain = row.get("onchain") or {}
            out.append(
                f"- **${row['symbol']}** score {row['score']:.0f} · {money(row['market_cap'])} cap · "
                f"pools {money(onchain.get('reserve_usd'))} · top10 "
                + (f"{onchain['top10_share']:.0f}%" if onchain.get('top10_share') is not None else "—")
            )
        out.append("")

    if traps:
        out.append("## Caught, and why")
        out.append("")
        for row in traps:
            hard = [f["text"] for f in row["flags"] if f["severity"] in ("hard", "risk")]
            onchain = row.get("onchain") or {}
            out.append(
                f"- **${row['symbol']}** — {hard[0] if hard else 'flagged'} "
                f"({money(row['market_cap'])} cap, pools {money(onchain.get('reserve_usd'))})"
            )
        out.append("")

    if changes.get("has_previous"):
        out.append("## What changed since the last run")
        out.append("")
        wrote = False
        if changes["new_entries"]:
            out.append("New to the board: " + ", ".join(
                f"${e['symbol']} ({e['score']:.0f})" for e in changes["new_entries"]) + ".")
            wrote = True
        if changes["movers"]:
            out.append("Biggest moves: " + ", ".join(
                f"${m['symbol']} {m['from']:.0f}→{m['to']:.0f}" for m in changes["movers"]) + ".")
            wrote = True
        if changes["verdict_changes"]:
            out.append("Verdict changes: " + ", ".join(
                f"${v['symbol']} {v['from']}→{v['to']}" for v in changes["verdict_changes"]) + ".")
            wrote = True
        if changes["dropped"]:
            out.append("Gone from the board: " + ", ".join(f"${d['symbol']}" for d in changes["dropped"]) + ".")
            wrote = True
        if not wrote:
            out.append("Nothing moved past the policy's thresholds.")
        if changes.get("policy_changed"):
            out.append("")
            out.append("**The policy changed between these two runs**, so a verdict that moved may be "
                       "the setting rather than the token.")
        out.append("")

    if distribution.get("reserve_usd") or distribution.get("cap_to_reserve"):
        out.append("## The tail's own numbers")
        out.append("")
        depth = distribution.get("reserve_usd")
        cap = distribution.get("cap_to_reserve")
        holders = distribution.get("holders")
        if depth:
            out.append(f"- Pool reserves across the tail: median {money(depth['median'])} "
                       f"(p10 {money(depth['p10'])}, p90 {money(depth['p90'])}, n={depth['n']}).")
        if cap:
            out.append(f"- Market cap per dollar of pool liquidity: median {times(cap['median'], 1)} "
                       f"(p10 {times(cap['p10'], 1)}, p90 {times(cap['p90'], 1)}).")
        if holders:
            out.append(f"- Holders: median {holders['median']:,.0f} (p10 {holders['p10']:,.0f}, "
                       f"p90 {holders['p90']:,.0f}).")
        out.append("")
        out.append("A row's figures are worth reading against these, not in the abstract.")
        out.append("")

    out.append("## How the score works")
    out.append("")
    weights = model["weights"]
    out.append(
        "Six terms in [0, 1] under these weights, times 100, minus the penalty each flag carries: "
        + ", ".join(f"{k} {v:.0f}" for k, v in weights.items())
        + ". A term the data cannot support is dropped and the rest renormalise, so a run without an "
        "API key is scored on what it has instead of on a zero it invented."
    )
    out.append("")
    from .research import summary as anchor_summary

    out.append("There is deliberately no fair-value number. " + anchor_summary(report.get("anchors") or []))
    out.append("")
    for reason in universe.get("excluded", [])[:6]:
        out.append(f"- Set aside: {reason['count']} rows — {reason['reason']} ({', '.join(reason['examples'])})")
    out.append("")
    out.append("## Sources")
    out.append("")
    seen = set()
    for call in report.get("provenance", []):
        key = (call["url"].split("/api/v3")[-1], call["source"])
        if key in seen:
            continue
        seen.add(key)
        out.append(f"- `{call['url']}` — {call['source']}, {call['fetched_at']}")
    out.append("")
    out.append("Data provided by [CoinGecko](https://www.coingecko.com/en/api). On-chain data provided by "
               "[GeckoTerminal](https://www.geckoterminal.com). Cross-checked against Solana mainnet RPC.")
    out.append("")
    return "\n".join(out)
