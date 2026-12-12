"""The brief is a view of the report: attribution present, no invented number, empty board handled."""

import unittest

from radar import brief


def report(rows, changes=None, anchors=None):
    return {
        "run_id": 1, "started_at": "2026-12-12T00:00:00Z", "finished_at": "2026-12-12T00:01:00Z",
        "mode": "cache",
        "universe": {"tokens": 559, "tail": 505, "verified": len(rows), "shortlisted": len(rows),
                     "cross_check_disagreements": 0, "slices": [], "excluded": []},
        "model": {"policy": {"tail_rank_min": 300, "pass_score": 68.0}, "weights": {"safety": 25.0},
                  "verdicts": {}, "distribution": {}},
        "rows": rows, "changes": changes or {"has_previous": False}, "notes": [], "provenance": [],
        "anchors": anchors or [],
    }


ROW = {
    "rank": 1, "coin_id": "stonk", "symbol": "STONK", "name": "Stonk", "mint": "Mint111",
    "market_cap": 41_000_000, "volume_24h": 4_300_000, "market_cap_rank": 419,
    "change_24h": 0.5, "change_7d": 27.4, "score": 95.1, "verdict": "PASS",
    "cap_to_reserve": 16.8, "cover_days": 0.6, "capacity_usd": 24_640,
    "onchain": {"reserve_usd": 2_464_000, "top10_share": 21.5, "holders": 117_898,
                "gt_score": 90.6, "mint_authority": "revoked", "freeze_authority": "revoked"},
    "flags": [], "links": {"geckoterminal": "https://example/1"},
}


class BriefTest(unittest.TestCase):
    def test_brief_carries_attribution_and_the_numbers(self):
        text = brief.render(report([ROW]))
        self.assertIn("Data provided by", text)
        self.assertIn("GeckoTerminal", text)
        self.assertIn("$STONK", text)
        self.assertIn("$41.00M market cap", text.replace("$41,000,000", "$41.00M"))
        self.assertIn("mint authority revoked", text)

    def test_brief_says_when_nothing_passed(self):
        text = brief.render(report([]))
        self.assertIn("Nothing passed at this policy", text)

    def test_anchor_numbers_come_from_the_research_not_a_constant(self):
        anchors = [{"anchor": "pool liquidity", "n": 104, "r2": 0.011, "b": 0.027,
                    "median_error_multiple": 1.8, "x": "", "y": "", "a": 0, "verdict": "rejected"}]
        text = brief.render(report([ROW], anchors=anchors))
        self.assertIn("pool liquidity R² 0.01 (n=104)", text)


if __name__ == "__main__":
    unittest.main()
