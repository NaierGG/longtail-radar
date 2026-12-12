"""Memory and the diff: what the next run is allowed to claim changed."""

import tempfile
import unittest
from pathlib import Path

from radar.store import Store, diff


def make_row(coin_id, symbol, score, verdict="PASS", rank=1):
    return {
        "rank": rank, "coin_id": coin_id, "symbol": symbol, "mint": "m" + coin_id,
        "score": score, "verdict": verdict, "market_cap": 1_000_000, "volume_24h": 100_000,
        "flags": [], "onchain": {"reserve_usd": 50_000, "holders": 500},
    }


def make_run(n=3):
    return {
        "started_at": "2026-12-12T00:00:00Z", "finished_at": "2026-12-12T00:01:00Z", "mode": "cache",
        "universe": {"tokens": 10, "tail": 8, "verified": n},
        "model": {"weights": {"safety": 25}, "policy": {"pass_score": 68}, "verdicts": {"PASS": 1},
                  "distribution": {}},
        "provenance": [], "report_path": None,
    }


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.store = Store(self.tmp / "radar.sqlite3")

    def test_a_run_round_trips(self):
        run_id = self.store.save_run(make_run(), [make_row("a", "AAA", 90.0), make_row("b", "BBB", 70.0, rank=2)])
        self.assertEqual(self.store.run_count(), 1)
        rows = self.store.rows_for(run_id)
        self.assertEqual([r["symbol"] for r in rows], ["AAA", "BBB"])
        self.assertEqual(self.store.last_run().run_id, run_id)

    def test_history_follows_one_token_across_runs(self):
        first = self.store.save_run(make_run(), [make_row("a", "AAA", 50.0)])
        second = self.store.save_run(make_run(), [make_row("a", "AAA", 82.0)])
        history = self.store.history("a")
        self.assertEqual([h["run_id"] for h in history], [second, first])
        self.assertEqual(history[0]["score"], 82.0)

    def test_diff_reports_new_movers_and_drops(self):
        previous = [make_row("a", "AAA", 50.0), make_row("b", "BBB", 60.0, rank=2)]
        current = [make_row("a", "AAA", 66.0), make_row("c", "CCC", 88.0, rank=2)]
        result = diff(previous, current)
        self.assertTrue(result["has_previous"])
        self.assertEqual([e["symbol"] for e in result["new_entries"]], ["CCC"])
        self.assertEqual([m["symbol"] for m in result["movers"]], ["AAA"])
        self.assertEqual([d["symbol"] for d in result["dropped"]], ["BBB"])

    def test_first_run_is_not_a_change(self):
        result = diff([], [make_row("a", "AAA", 50.0)])
        self.assertFalse(result["has_previous"])
        self.assertEqual(result["new_entries"], [])

    def test_verdict_flip_is_reported(self):
        result = diff([make_row("a", "AAA", 70.0, "PASS")], [make_row("a", "AAA", 40.0, "THIN")])
        self.assertEqual(result["verdict_changes"][0]["to"], "THIN")


if __name__ == "__main__":
    unittest.main()
