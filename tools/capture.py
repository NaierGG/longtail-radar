"""Capture the CoinGecko responses the radar runs on, into data/cache.

The cache is what makes a demo reproducible: a judge can run the radar with no API key and no
network, over real data, with the capture time printed on every screen.

    python3 tools/capture.py                 # default slices
    python3 tools/capture.py --pages 3       # deeper Solana pages

The public tier paces at about one call every 21 seconds; an Analyst key makes this fast:
    COINGECKO_API_KEY=CG-... COINGECKO_TIER=analyst python3 tools/capture.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from radar.cg import CoinGecko, CoinGeckoError  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="capture CoinGecko responses into data/cache")
    parser.add_argument("--pages", type=int, default=2, help="pages of the Solana ecosystem board")
    parser.add_argument("--tail-pages", type=int, default=1, help="pages of the Solana meme board")
    parser.add_argument("--cache", default=str(ROOT / "data" / "cache"))
    parser.add_argument("--min-interval", type=float, default=None)
    args = parser.parse_args()

    client = CoinGecko(
        api_key=os.environ.get("COINGECKO_API_KEY"),
        tier=os.environ.get("COINGECKO_TIER", "analyst"),
        cache_dir=args.cache,
        min_interval=args.min_interval,
        max_retries=4,
    )

    jobs: list[tuple[str, str, dict | None]] = [
        ("coins/list", "/coins/list", {"include_platform": "true"}),
        ("coins/categories", "/coins/categories", None),
    ]
    for page in range(1, args.pages + 1):
        jobs.append(
            (
                f"coins/markets solana-ecosystem p{page}",
                "/coins/markets",
                {
                    "vs_currency": "usd",
                    "order": "market_cap_desc",
                    "per_page": 250,
                    "page": page,
                    "price_change_percentage": "24h,7d,30d",
                    "sparkline": "false",
                    "category": "solana-ecosystem",
                },
            )
        )
    for page in range(1, args.tail_pages + 1):
        jobs.append(
            (
                f"coins/markets solana-meme-coins p{page}",
                "/coins/markets",
                {
                    "vs_currency": "usd",
                    "order": "market_cap_desc",
                    "per_page": 250,
                    "page": page,
                    "price_change_percentage": "24h,7d,30d",
                    "sparkline": "false",
                    "category": "solana-meme-coins",
                },
            )
        )
    jobs.append(("search/trending", "/search/trending", None))

    captured: list[dict] = []
    for label, path, params in jobs:
        try:
            answer = client.refresh(path, params, label)
            rows = answer.data if isinstance(answer.data, list) else [answer.data]
            captured.append(
                {"label": label, "url": answer.url, "fetched_at": answer.fetched_at, "rows": len(rows)}
            )
            print(f"ok   {label}  rows={len(rows)}  {answer.fetched_at}", flush=True)
        except CoinGeckoError as error:
            print(f"FAIL {label}: {error}", flush=True)

    manifest = ROOT / "data" / "capture-manifest.json"
    manifest.write_text(json.dumps(captured, indent=2), encoding="utf-8")
    print(f"\n{len(captured)}/{len(jobs)} slices captured -> {manifest}")
    return 0 if captured else 1


if __name__ == "__main__":
    raise SystemExit(main())
