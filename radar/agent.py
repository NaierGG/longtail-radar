"""The agent: perceive, screen, verify, decide, remember, report.

One `scan()` is one full cycle, the same one `--loop` repeats:

    perceive   CoinGecko: the Solana boards, the coin list that maps every id to its mint,
               and the trending board for context
    shortlist  the tail, biggest markets first — verification calls are not free
    verify     each shortlisted mint twice: GeckoTerminal's token info and pool reserves through
               CoinGecko, and the mint account and largest accounts through Solana RPC
    decide     the gate: score, verdict, and the two numbers a position needs
    remember   write the run to SQLite and diff it against the last one
    report     a Markdown brief and a JSON board, every figure carrying its source
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import brief as brief_mod
from . import model
from . import research
from .cg import CoinGecko, CoinGeckoError, utc_now
from .onchain import verify
from .policy import Policy
from .solana import Solana
from .store import Store, diff

DEFAULT_SLICES: tuple[tuple[str, int], ...] = (
    ("solana-ecosystem", 1),
    ("solana-ecosystem", 2),
    ("solana-ecosystem", 3),
    ("solana-ecosystem", 4),
    ("solana-meme-coins", 1),
    ("solana-meme-coins", 2),
)


@dataclass
class Radar:
    client: CoinGecko
    policy: Policy = field(default_factory=Policy)
    rpc: Solana | None = None
    store: Store | None = None
    use_onchain_api: bool = True
    verify_chain: bool = True

    def scan(
        self,
        slices: tuple[tuple[str, int], ...] = DEFAULT_SLICES,
        shortlist: int | None = None,
        save: bool = True,
    ) -> dict:
        started = utc_now()
        notes: list[str] = []

        # ---------------------------------------------------------- perceive
        coin_list = self.client.coin_list()
        platforms: dict[str, str | None] = {}
        for coin in coin_list.data if isinstance(coin_list.data, list) else []:
            if not isinstance(coin, dict):
                continue
            mint = (coin.get("platforms") or {}).get("solana")
            platforms[str(coin.get("id"))] = mint if isinstance(mint, str) else None

        rows_by_id: dict[str, dict] = {}
        fetched_slices: list[dict] = []
        for category, page in slices:
            try:
                payload = self.client.markets(category, page)
            except CoinGeckoError as error:
                notes.append(f"page {category}#{page} failed: {error}")
                continue
            data = payload.data if isinstance(payload.data, list) else []
            fetched_slices.append(
                {"category": category, "page": page, "rows": len(data), "fetched_at": payload.fetched_at,
                 "source": payload.source}
            )
            for row in data:
                if isinstance(row, dict) and row.get("id"):
                    rows_by_id[str(row["id"])] = {**row, "category": category}
            if len(data) < 250:
                break

        trending_ids: set[str] = set()
        try:
            trending = self.client.trending()
            if isinstance(trending.data, dict):
                for entry in trending.data.get("coins", []):
                    item = entry.get("item") or {}
                    if item.get("id"):
                        trending_ids.add(str(item["id"]))
        except CoinGeckoError as error:
            notes.append(f"trending board unavailable: {error}")

        # --------------------------------------------------------- shortlist
        tokens, excluded = model.build_universe(list(rows_by_id.values()), platforms, self.policy)
        if len(tokens) < 20:
            raise RuntimeError(
                f"only {len(tokens)} eligible tokens after filtering: the gate needs a real universe"
            )
        mints = model.shortlist_mints(tokens, self.policy)
        if shortlist is not None:
            mints = mints[:shortlist]

        # ------------------------------------------------------------ verify
        facts: dict[str, model.ChainFacts] = {}
        if self.use_onchain_api or self.verify_chain:
            facts = verify(
                self.client if self.use_onchain_api else None,
                self.rpc if self.verify_chain else None,
                mints,
                use_onchain_api=self.use_onchain_api,
            )
        verified = sum(1 for f in facts.values() if f.error is None and (f.reserve_usd or f.supply))
        disagreed = sum(1 for f in facts.values() if any("disagreement" in c for c in f.checks))

        # ------------------------------------------------------------ decide
        scored = model.screen(tokens, self.policy, facts)
        rows = [model.row_payload(row, {"markets": "coins/markets", "coin_list": "coins/list"}) for row in scored]
        for row in rows:
            row["trending"] = row["coin_id"] in trending_ids

        counts: dict[str, int] = {}
        for row in rows:
            counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1

        report: dict = {
            "started_at": started,
            "finished_at": utc_now(),
            "mode": self._mode(),
            "universe": {
                "tokens": len(tokens),
                "tail": len(model.tail_of(tokens, self.policy)),
                "shortlisted": len(mints),
                "verified": verified,
                "cross_check_disagreements": disagreed,
                "slices": fetched_slices,
                "excluded": [{"reason": e.reason, "count": e.count, "examples": e.examples} for e in excluded],
            },
            "model": {
                "policy": self.policy.as_dict(),
                "weights": {
                    "safety": self.policy.w_safety,
                    "depth": self.policy.w_depth,
                    "capacity": self.policy.w_capacity,
                    "holders": self.policy.w_holders,
                    "authenticity": self.policy.w_authenticity,
                    "market": self.policy.w_market,
                },
                "verdicts": counts,
                "distribution": model.distribution(scored),
            },
            "rows": rows,
            "changes": {"has_previous": False},
            "notes": notes,
            "provenance": self.client.provenance.as_list(),
            "attribution": "Data provided by CoinGecko. On-chain data provided by GeckoTerminal.",
        }

        # ---------------------------------------------------------- remember
        if self.store is not None and save:
            previous_run = self.store.last_run()
            previous_rows = self.store.rows_for(previous_run.run_id) if previous_run else []
            report["changes"] = diff(previous_rows, rows)
            if previous_run is not None:
                try:
                    previous_policy = json.loads(previous_run.policy_json or "{}")
                except ValueError:
                    previous_policy = {}
                report["changes"]["policy_changed"] = previous_policy != self.policy.as_dict()
            report["run_id"] = self.store.save_run(report, rows)
        else:
            report["run_id"] = None

        report["brief_md"] = brief_mod.render(report)
        return report

    # ---------------------------------------------------------------- helpers

    def _mode(self) -> str:
        calls = self.client.provenance.as_list()
        if not calls:
            return "empty"
        live = sum(1 for c in calls if c["source"] == "live")
        if live == 0:
            return "cache"
        if live == len(calls):
            return "live"
        return f"mixed ({live}/{len(calls)} live)"

    def scan_and_write(self, out_dir: str | Path, **kwargs) -> dict:
        """A scan plus the two artefacts a human and a machine each want."""
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        report = self.scan(**kwargs)
        anchors = research.load(out)
        if anchors:
            # The brief quotes the anchor test's own numbers when it has been run in this out dir.
            report["anchors"] = anchors
            report["brief_md"] = brief_mod.render(report)
        (out / "board.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        (out / "brief.md").write_text(report["brief_md"], encoding="utf-8")
        if self.store is not None and report.get("run_id"):
            self.store.attach_report(int(report["run_id"]), str(out / "board.json"))
        return report
