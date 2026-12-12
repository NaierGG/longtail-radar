"""`python -m radar` — the agent's command line.

    scan      one full cycle: perceive, screen, verify, decide, remember, write board.json + brief.md
    memo      one token, everything the radar knows, with the source of every figure
    serve     the dashboard and the JSON API
    loop      scan every N seconds, the way the agent runs on its own
    mcp       expose the radar's tools to an LLM agent over stdio
    status    what the last run said, in one screen
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from .agent import DEFAULT_SLICES, Radar
from .cg import CoinGecko
from .policy import Policy
from .solana import Solana
from .store import Store

ROOT = Path(__file__).resolve().parents[1]


def _paths(args) -> tuple[Path, Path, Path]:
    data = Path(args.data_dir)
    return data / "cache", data / "radar.sqlite3", Path(args.out_dir)


def build_radar(args, offline: bool = False) -> Radar:
    cache_dir, db_path, _ = _paths(args)
    key = os.environ.get("COINGECKO_API_KEY") or None
    tier = os.environ.get("COINGECKO_TIER", "analyst")
    client = CoinGecko(
        api_key=key,
        tier=tier,
        cache_dir=cache_dir,
        offline=offline,
        min_interval=float(os.environ["COINGECKO_MIN_INTERVAL"]) if os.environ.get("COINGECKO_MIN_INTERVAL") else None,
    )
    rpc = None if args.no_chain else Solana(
        endpoint=os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com"),
        cache_dir=cache_dir / "solana",
        ttl=float(args.chain_ttl),
        offline=offline,
    )
    policy = Policy.load(args.policy)
    store = Store(db_path)
    return Radar(
        client=client,
        policy=policy,
        rpc=rpc,
        store=store,
        # Without a key the onchain endpoints answer 401 live — but the repository ships their
        # captured answers, so a key-less run still replays them instead of skipping the gate.
        use_onchain_api=not args.no_onchain_api,
    )


def _print_summary(report: dict) -> None:
    universe = report["universe"]
    verdicts = report["model"]["verdicts"]
    print(
        f"{universe['tokens']:,} tokens screened · {universe['tail']:,} in the tail · "
        f"{universe['verified']} verified on chain · mode {report['mode']}"
    )
    print(
        "gate: " + " · ".join(f"{k} {v}" for k, v in sorted(verdicts.items()))
        + f" · cross-check disagreements {universe['cross_check_disagreements']}"
    )
    for row in report["rows"][: int(os.environ.get("RADAR_PRINT", "10"))]:
        onchain = row["onchain"]
        flags = ", ".join(f["code"] for f in row["flags"] if f["severity"] != "info")
        print(
            f"{row['rank']:>3}. {row['symbol']:<10} {row['verdict']:<10} score {('%.1f' % row['score']) if row['score'] is not None else '  -  '}  "
            f"cap {row['market_cap'] / 1e6:>8.2f}M  pools {str(round((onchain.get('reserve_usd') or 0) / 1e3)) + 'k':>8}  "
            f"top10 {(str(round(onchain['top10_share'])) + '%') if onchain.get('top10_share') is not None else '-':>7}  holders {str(onchain.get('holders') or '-'):>7}  "
            f"mint {row['onchain']['mint_authority'] or 'unread':<8} {flags}"
        )


def cmd_scan(args) -> int:
    radar = build_radar(args, offline=args.offline)
    slices = DEFAULT_SLICES[: args.pages] if args.pages else DEFAULT_SLICES
    report = radar.scan_and_write(
        args.out_dir,
        slices=slices,
        shortlist=args.shortlist,
    )
    _print_summary(report)
    if report["notes"]:
        for note in report["notes"]:
            print(f"note: {note}", file=sys.stderr)
    print(f"wrote {Path(args.out_dir) / 'board.json'} and {Path(args.out_dir) / 'brief.md'}")
    return 0


def cmd_memo(args) -> int:
    radar = build_radar(args, offline=args.offline)
    store = radar.store
    assert store is not None
    run = store.last_run()
    if run is None:
        print("no run yet: `python -m radar scan` first", file=sys.stderr)
        return 2
    rows = store.rows_for(run.run_id)
    needle = args.token.lower()
    match = next(
        (r for r in rows if needle in (r["coin_id"].lower(), r["symbol"].lower(), (r["mint"] or "").lower())),
        None,
    )
    if match is None:
        print(f"{args.token}: not on the last board", file=sys.stderr)
        return 1
    history = store.history(match["coin_id"])
    print(f"# ${match['symbol']} — {match['name']}")
    print(json.dumps({"row": match, "history": history}, indent=2, ensure_ascii=False))
    return 0


def cmd_research(args) -> int:
    from . import research
    from . import model as model_mod

    radar = build_radar(args, offline=args.offline)
    coin_list = radar.client.coin_list()
    platforms = {
        str(c.get("id")): (c.get("platforms") or {}).get("solana")
        for c in (coin_list.data if isinstance(coin_list.data, list) else [])
        if isinstance(c, dict)
    }
    rows: dict[str, dict] = {}
    for category, page in DEFAULT_SLICES[: args.pages or len(DEFAULT_SLICES)]:
        try:
            for row in radar.client.markets(category, page).data:
                rows[row["id"]] = {**row, "category": category}
        except Exception:
            continue
    tokens, _ = model_mod.build_universe(list(rows.values()), platforms, radar.policy)
    results = research.anchors(tokens, radar.client, model_mod.shortlist_mints(tokens, radar.policy))
    target = research.save(results, args.out_dir)
    print(research.render(results))
    print(f"\nwrote {target}")
    return 0


def cmd_export(args) -> int:
    from .export import export

    target = export(args.out_dir)
    print(f"wrote {target}: open it in a browser, no server needed")
    return 0


def cmd_status(args) -> int:
    radar = build_radar(args, offline=True)
    store = radar.store
    assert store is not None
    run = store.last_run()
    if run is None:
        print("no runs yet")
        return 2
    print(f"last run #{run.run_id} at {run.finished_at} ({run.mode}) — {run.universe:,} tokens, "
          f"{run.tail:,} in the tail, {run.verified} verified")
    print(f"runs stored: {store.run_count()}")
    if run.report_path and Path(run.report_path).exists():
        print(f"board: {run.report_path}")
    return 0


def cmd_serve(args) -> int:
    from .server import serve

    return serve(
        host=args.host,
        port=args.port,
        out_dir=args.out_dir,
        data_dir=args.data_dir,
        policy_path=args.policy,
    )


def cmd_loop(args) -> int:
    radar = build_radar(args, offline=args.offline)
    slices = DEFAULT_SLICES[: args.pages] if args.pages else DEFAULT_SLICES
    while True:
        started = time.time()
        try:
            report = radar.scan_and_write(args.out_dir, slices=slices, shortlist=args.shortlist)
            _print_summary(report)
        except Exception as error:  # a loop that dies on one bad cycle is not an agent
            print(f"cycle failed: {error}", file=sys.stderr)
        elapsed = time.time() - started
        sleep = max(5.0, args.interval - elapsed)
        print(f"next cycle in {sleep:.0f}s", file=sys.stderr)
        time.sleep(sleep)


def cmd_mcp(args) -> int:
    from .mcp_server import main as mcp_main

    return mcp_main(args)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="radar", description="LongTail Radar — a Solana long-tail screening agent")
    parser.add_argument("--data-dir", default=str(ROOT / "data"))
    parser.add_argument("--out-dir", default=str(ROOT / "out"))
    parser.add_argument("--policy", default=str(ROOT / "config" / "policy.json"))
    parser.add_argument("--offline", action="store_true", help="never touch the network; replay the cache")
    parser.add_argument("--no-chain", action="store_true", help="skip the Solana RPC cross-check")
    parser.add_argument("--no-onchain-api", action="store_true", help="skip GeckoTerminal token info")
    parser.add_argument("--chain-ttl", default="3600", help="seconds a chain read stays cached")

    # The same switches are accepted after the command (`radar scan --offline`), which is how the
    # README writes them; SUPPRESS keeps a top-level value from being overwritten by the default.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--data-dir", default=argparse.SUPPRESS)
    shared.add_argument("--out-dir", default=argparse.SUPPRESS)
    shared.add_argument("--policy", default=argparse.SUPPRESS)
    shared.add_argument("--offline", action="store_true", default=argparse.SUPPRESS)
    shared.add_argument("--no-chain", action="store_true", default=argparse.SUPPRESS)
    shared.add_argument("--no-onchain-api", action="store_true", default=argparse.SUPPRESS)
    shared.add_argument("--chain-ttl", default=argparse.SUPPRESS)

    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", parents=[shared], help="run one screening cycle")
    scan.add_argument("--pages", type=int, default=0, help="how many market pages (default: all in DEFAULT_SLICES)")
    scan.add_argument("--shortlist", type=int, default=None)
    scan.set_defaults(func=cmd_scan)

    research_parser = sub.add_parser("research", parents=[shared], help="test the valuation anchors on the tail's own data")
    research_parser.add_argument("--pages", type=int, default=0)
    research_parser.set_defaults(func=cmd_research)

    memo = sub.add_parser("memo", parents=[shared], help="everything known about one token")
    memo.add_argument("token")
    memo.set_defaults(func=cmd_memo)

    export_parser = sub.add_parser("export", parents=[shared], help="one self-contained HTML of the last board")
    export_parser.set_defaults(func=cmd_export)

    status = sub.add_parser("status", parents=[shared], help="what the last run said")
    status.set_defaults(func=cmd_status)

    serve_parser = sub.add_parser("serve", parents=[shared], help="dashboard + JSON API")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8787)
    serve_parser.set_defaults(func=cmd_serve)

    loop = sub.add_parser("loop", parents=[shared], help="scan on an interval")
    loop.add_argument("--interval", type=float, default=3600.0)
    loop.add_argument("--pages", type=int, default=0)
    loop.add_argument("--shortlist", type=int, default=None)
    loop.set_defaults(func=cmd_loop)

    mcp = sub.add_parser("mcp", parents=[shared], help="MCP server over stdio")
    mcp.set_defaults(func=cmd_mcp)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
