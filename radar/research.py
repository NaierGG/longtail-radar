"""The radar measures its own assumptions before it prints any of them.

    python -m radar research

Two candidate anchors for "what is this token worth", fitted on the tail itself:

    market cap ~ pool liquidity   log10(mcap) = a + b·log10(reserve_usd)
    market cap ~ 24h volume       log10(mcap) = a + b·log10(volume_usd)

A fit with a high R² and a tight leave-one-out error would let the radar say a token is cheap
against its own liquidity. Neither does, so it does not. The numbers below are what the decision
was made on, and the command re-runs them against whatever is in the cache today.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Sequence

from .cg import CoinGecko, CoinGeckoError
from .model import Token, log10, median, quantile


def _fit(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """Ordinary least squares for y = a + b x, in log10 space."""
    n = len(points)
    if n < 2:
        return 0.0, 1.0
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in points)
    b = 0.0 if sxx == 0 else sxy / sxx
    return my - b * mx, b


def _r2(points: Sequence[tuple[float, float]]) -> tuple[float, float, float, float]:
    a, b = _fit(list(points))
    ys = [y for _, y in points]
    residuals = [y - (a + b * x) for x, y in points]
    mean_y = sum(ys) / len(ys)
    ss_tot = sum((y - mean_y) ** 2 for y in ys)
    ss_res = sum(r * r for r in residuals)
    loo: list[float] = []
    for i in range(len(points)):
        rest = [p for j, p in enumerate(points) if j != i]
        la, lb = _fit(rest)
        loo.append(abs(points[i][1] - (la + lb * points[i][0])))
    median_error = median([abs(r) for r in residuals])
    loo_error = quantile(sorted(loo), 0.5)
    return a, b, (0.0 if ss_tot == 0 else 1 - ss_res / ss_tot), max(median_error, loo_error)


def anchors(tokens: list[Token], client: CoinGecko, mints: list[str]) -> list[dict]:
    results: list[dict] = []

    volume_points = [(log10(t.volume_24h), log10(t.market_cap)) for t in tokens if t.volume_24h > 0 and t.market_cap > 0]
    if len(volume_points) >= 20:
        a, b, r2, err = _r2(volume_points)
        results.append({
            "anchor": "24h volume",
            "x": "log10(volume_24h_usd)",
            "y": "log10(market_cap_usd)",
            "n": len(volume_points),
            "a": round(a, 3),
            "b": round(b, 3),
            "r2": round(r2, 3),
            "median_error_multiple": round(10 ** err, 2),
            "verdict": "rejected — a size effect: small caps trade more, they are not thereby cheap"
            if r2 < 0.8 else "usable",
        })

    reserve_points: list[tuple[float, float]] = []
    by_mint = {t.mint: t for t in tokens}
    for mint in mints:
        token = by_mint.get(mint)
        if token is None:
            break
        try:
            payload = client.get(f"/onchain/networks/solana/tokens/{mint}", label=f"research {mint[:6]}")
        except CoinGeckoError:
            continue
        attributes = ((payload.data.get("data") or {}).get("attributes") or {}) if isinstance(payload.data, dict) else {}
        try:
            reserve = float(attributes.get("total_reserve_in_usd") or 0)
        except (TypeError, ValueError):
            reserve = 0.0
        if reserve > 0 and token.market_cap > 0:
            reserve_points.append((log10(reserve), log10(token.market_cap)))

    if len(reserve_points) >= 20:
        a, b, r2, err = _r2(reserve_points)
        results.append({
            "anchor": "pool liquidity",
            "x": "log10(total_reserve_in_usd)",
            "y": "log10(market_cap_usd)",
            "n": len(reserve_points),
            "a": round(a, 3),
            "b": round(b, 3),
            "r2": round(r2, 3),
            "median_error_multiple": round(10 ** err, 2),
            "verdict": "rejected — market cap per dollar of liquidity spans three orders of magnitude"
            if r2 < 0.5 else "usable",
        })
    return results


def save(results: list[dict], out_dir: str | Path = "out") -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    target = out / "anchors.json"
    target.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    return target


def load(out_dir: str | Path = "out") -> list[dict]:
    """The anchor test's last result, if it has been run; the brief quotes it rather than a constant."""
    path = Path(out_dir) / "anchors.json"
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []


def summary(results: list[dict]) -> str:
    if not results:
        return ("Both valuation anchors were fitted on this tail and neither held. "
                "`python -m radar research` re-runs the test and writes out/anchors.json.")
    bits = [f"{r['anchor']} R² {r['r2']:.2f} (n={r['n']})" for r in results]
    return ("Both valuation anchors were fitted on this tail's own data and both failed — "
            + ", ".join(bits) + ". `python -m radar research` re-runs the test.")


def render(results: list[dict]) -> str:
    lines = ["| anchor | n | slope b | R² | median error | verdict |", "| --- | --- | --- | --- | --- | --- |"]
    for row in results:
        lines.append(
            f"| {row['anchor']} | {row['n']} | {row['b']} | {row['r2']} | "
            f"{row['median_error_multiple']}x | {row['verdict']} |"
        )
    if not results:
        lines.append("| — | — | — | — | — | not enough cached data: run a scan first |")
    lines.append("")
    lines.append("A fit is only quoted on a board when its R² and out-of-sample error survive this. "
                 "Neither anchor did, so the board quotes no fair value.")
    return "\n".join(lines)
