"""An MCP server, so any AI agent can ask this radar a question over stdio.

    claude mcp add longtail -- python3 -m radar mcp

Tools are read-only views of the last run: an agent calls them the way a person reads the board.
Nothing here spends an API key or starts a scan, which is what makes it safe to hand to a model
that is mid-conversation with a user.

Protocol: JSON-RPC 2.0, one JSON object per line on stdin and stdout (MCP's stdio transport).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "longtail-radar", "version": "1.0.0"}

TOOLS = [
    {
        "name": "screen_long_tail",
        "description": (
            "List the screened Solana long-tail tokens from the last radar run. Each row carries the "
            "gate's verdict, its score, pool depth, holders, top-10 concentration, mint and freeze "
            "authority, and the position size the pool absorbs for ~2% price impact. Data is "
            "CoinGecko and GeckoTerminal, cross-checked against Solana RPC."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "verdict": {"type": "string", "enum": ["PASS", "WATCH", "THIN", "TRAP", "ANY"],
                            "description": "which verdicts to include (default PASS)"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "rows to return (default 10)"},
                "min_depth_usd": {"type": "number", "description": "only tokens whose pools hold at least this much"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "token_report",
        "description": (
            "Everything the radar knows about one token: market row, on-chain facts, the score's terms, "
            "every flag with its reason, and the endpoints each figure came from."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"token": {"type": "string", "description": "CoinGecko id, ticker, or Solana mint address"}},
            "required": ["token"],
            "additionalProperties": False,
        },
    },
    {
        "name": "what_changed",
        "description": "What the latest run says that the run before it did not: new entries, score moves, verdict flips.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "read_brief",
        "description": "The agent's own Markdown brief for the last run, with sources listed at the end.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "gate_method",
        "description": (
            "How a score is built: the policy weights, the thresholds, the risk penalties, and why the "
            "radar prints no fair value. Ask this before quoting a score to anyone."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


class Radar:
    """The last run's artefacts, loaded lazily and never written."""

    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self._board: dict | None = None

    @property
    def board(self) -> dict:
        if self._board is None:
            path = self.out_dir / "board.json"
            if not path.exists():
                raise RuntimeError("no run yet: run `python -m radar sync` or the CLI scan first")
            self._board = json.loads(path.read_text(encoding="utf-8"))
        return self._board

    # ------------------------------------------------------------------ tools

    def screen_long_tail(self, verdict: str = "PASS", limit: int = 10, min_depth_usd: float = 0.0) -> str:
        rows = self.board["rows"]
        wanted = None if verdict.upper() == "ANY" else verdict.upper()
        picked = [
            r for r in rows
            if (wanted is None or r["verdict"] == wanted)
            and (r["onchain"].get("reserve_usd") or 0) >= min_depth_usd
        ][:limit]
        if not picked:
            return f"No {verdict} rows in the last run ({self.board['universe']['verified']} tokens verified)."
        lines = [
            f"Run {self.board.get('run_id')} · {self.board['finished_at']} · mode {self.board['mode']} · "
            f"{self.board['universe']['tokens']} tokens screened, {self.board['universe']['verified']} verified"
        ]
        for r in picked:
            o = r["onchain"]
            flags = ", ".join(f["code"] for f in r["flags"] if f["severity"] != "info") or "no flags"
            lines.append(
                f"{r['rank']}. ${r['symbol']} ({r['name']}) — {r['verdict']}, score {r['score']}\n"
                f"   cap ${r['market_cap']:,} · pools ${(o.get('reserve_usd') or 0):,} · "
                f"{r['cap_to_reserve'] or '—'}x cap/pool · holders {o.get('holders')} · "
                f"top10 {o.get('top10_share')}% · mint auth {o.get('mint_authority')} · "
                f"freeze {o.get('freeze_authority')}\n"
                f"   2% position ≈ ${r['capacity_usd'] or 0:,} · {flags}\n"
                f"   mint {r['mint']} · coingecko.com/en/coins/{r['coin_id']}"
            )
        return "\n".join(lines)

    def token_report(self, token: str) -> str:
        needle = token.lower().strip()
        for r in self.board["rows"]:
            if needle in (r["coin_id"].lower(), r["symbol"].lower(), (r["mint"] or "").lower()):
                return json.dumps(r, indent=2, ensure_ascii=False)
        return f"{token} is not on the last board ({len(self.board['rows'])} rows)."

    def what_changed(self) -> str:
        changes = self.board.get("changes") or {}
        if not changes.get("has_previous"):
            return "This is the first run in the store: nothing to compare against yet."
        if not any(changes.get(k) for k in ("new_entries", "movers", "verdict_changes", "dropped")):
            return "Nothing moved past the policy's thresholds since the previous run."
        return json.dumps(changes, indent=2, ensure_ascii=False)

    def read_brief(self) -> str:
        path = self.out_dir / "brief.md"
        if path.exists():
            return path.read_text(encoding="utf-8")
        return self.board.get("brief_md", "no brief")

    def gate_method(self) -> str:
        model = self.board["model"]
        weights = model["weights"]
        return (
            "score = sum(term x weight) / sum(weights) x 100 - penalties; terms are in [0,1] and a term\n"
            "without data is dropped (weights renormalise).\n"
            f"weights: {json.dumps(weights)}\n"
            f"thresholds: pass >= {model['policy']['pass_score']}, watch >= {model['policy']['watch_score']}; "
            f"hard flags: {', '.join(model['policy']['hard_flags'])}\n"
            f"verdicts this run: {json.dumps(model['verdicts'])}\n"
            "No fair value is printed. " + __import__("radar.research", fromlist=["summary"]).summary(
                __import__("radar.research", fromlist=["load"]).load(self.out_dir)
            ) + "\n"
            "Attribution: data provided by CoinGecko, on-chain data provided by GeckoTerminal."
        )

    def call(self, name: str, arguments: dict) -> str:
        if name == "screen_long_tail":
            return self.screen_long_tail(
                arguments.get("verdict", "PASS"),
                int(arguments.get("limit", 10)),
                float(arguments.get("min_depth_usd", 0) or 0),
            )
        if name == "token_report":
            return self.token_report(str(arguments.get("token", "")))
        if name == "what_changed":
            return self.what_changed()
        if name == "read_brief":
            return self.read_brief()
        if name == "gate_method":
            return self.gate_method()
        raise KeyError(name)


def _reply(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(radar: Radar, request: dict) -> dict | None:
    method = request.get("method")
    request_id = request.get("id")
    is_notification = "id" not in request

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": request_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": (
                    "LongTail Radar screens Solana's long tail with CoinGecko and GeckoTerminal data, "
                    "cross-checked against Solana RPC. Every number you get from a tool is traceable to "
                    "an endpoint; quote it with its run time. The radar never prints a fair value and "
                    "neither should you."
                ),
            },
        }
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = request.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            text = radar.call(name, arguments)
            return {
                "jsonrpc": "2.0", "id": request_id,
                "result": {"content": [{"type": "text", "text": text}], "isError": False},
            }
        except KeyError:
            return {"jsonrpc": "2.0", "id": request_id,
                    "error": {"code": -32602, "message": f"unknown tool: {name}"}}
        except Exception as error:  # tool failures belong in the result, not the transport
            return {"jsonrpc": "2.0", "id": request_id,
                    "result": {"content": [{"type": "text", "text": f"tool failed: {error}"}], "isError": True}}
    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": f"unknown method: {method}"}}


def main(args: argparse.Namespace | None = None) -> int:
    out_dir = Path(getattr(args, "out_dir", None) or (ROOT / "out"))
    radar = Radar(out_dir)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            _reply({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        response = handle(radar, request)
        if response is not None:
            _reply(response)
    return 0
