"""The gate's arithmetic: universe filters, terms, hard flags, and the unverified state."""

import unittest

from radar import model
from radar.policy import Policy


def row(coin_id, symbol, mcap, volume, rank=900, price=0.02, **extra):
    base = {
        "id": coin_id,
        "symbol": symbol,
        "name": symbol.title(),
        "current_price": price,
        "market_cap": mcap,
        "total_volume": volume,
        "fully_diluted_valuation": mcap,
        "market_cap_rank": rank,
        "circulating_supply": mcap / price if price else 0,
        "price_change_percentage_24h_in_currency": 1.0,
        "price_change_percentage_7d_in_currency": 2.0,
        "price_change_percentage_30d_in_currency": 3.0,
        "ath_change_percentage": -70.0,
    }
    base.update(extra)
    return base


PLATFORMS = {
    "alpha": "MintAlpha111111111111111111111111111111111",
    "beta": "MintBeta1111111111111111111111111111111111",
    "dup1": "MintDup11111111111111111111111111111111111",
    "dup2": "MintDup22222222222222222222222222222222222",
    "usdc": "MintUsdc1111111111111111111111111111111111",
    "dust": "MintDust1111111111111111111111111111111111",
    "quiet": "MintQuiet111111111111111111111111111111111",
    "nopegged": None,
}


class UniverseTest(unittest.TestCase):
    def setUp(self):
        self.policy = Policy()
        self.rows = [
            row("alpha", "ALP", 5_000_000, 500_000),
            row("beta", "BET", 2_000_000, 200_000),
            row("dup1", "DUP", 900_000, 90_000),
            row("dup2", "DUP", 1_400_000, 90_000),
            row("nopegged", "GHOST", 3_000_000, 100_000),
            row("usdc", "USDC", 50_000_000_000, 5_000_000_000, price=1.0),
            row("dust", "DUST", 20_000, 5_000),
            row("quiet", "QUIET", 4_000_000, 100),
        ]
        self.platforms = dict(PLATFORMS)

    def test_universe_keeps_only_tradeable_solana_rows(self):
        tokens, excluded = model.build_universe(self.rows, self.platforms, self.policy)
        symbols = {t.symbol for t in tokens}
        self.assertEqual(symbols, {"ALP", "BET", "DUP"})
        reasons = {e.reason for e in excluded}
        self.assertTrue(any("no Solana mint" in r for r in reasons))
        self.assertTrue(any("market cap under" in r for r in reasons))
        self.assertTrue(any("24h volume under" in r for r in reasons))

    def test_duplicate_ticker_keeps_the_deeper_market(self):
        tokens, _ = model.build_universe(self.rows, self.platforms, self.policy)
        dup = next(t for t in tokens if t.symbol == "DUP")
        self.assertEqual(dup.coin_id, "dup2")
        self.assertEqual(dup.mint, PLATFORMS["dup2"])

    def test_dollar_peg_is_set_aside(self):
        tokens, excluded = model.build_universe(self.rows, self.platforms, self.policy)
        self.assertNotIn("USDC", {t.symbol for t in tokens})
        self.assertTrue(any("dollar peg" in e.reason for e in excluded))


class ScoreTest(unittest.TestCase):
    def setUp(self):
        self.policy = Policy()
        self.token = model.Token(
            coin_id="alpha", symbol="ALP", name="Alpha", mint="MintAlpha", price=0.01,
            market_cap=5_000_000, volume_24h=500_000, fdv=6_000_000, rank=900,
            change_24h=1.0, change_7d=2.0, change_30d=3.0, ath=0.1, ath_change=-70.0,
            ath_date=None, atl_date=None, circulating=500_000_000, total_supply=600_000_000,
            image=None, last_updated=None, category="solana",
        )

    def clean_facts(self, **overrides):
        facts = model.ChainFacts(
            mint="MintAlpha", source="coingecko-onchain", fetched_at="2026-12-12T00:00:00Z",
            reserve_usd=800_000, supply=500_000_000, mint_authority="revoked",
            freeze_authority="revoked", top10_share=30.0, holders=20_000, gt_score=85.0,
            verified=True, has_social=True, volume_24h_onchain=400_000,
        )
        for key, value in overrides.items():
            setattr(facts, key, value)
        return facts

    def test_clean_token_passes(self):
        scored = model.score_token(self.token, self.policy, self.clean_facts())
        self.assertEqual(scored.verdict, "PASS")
        self.assertGreaterEqual(scored.score, self.policy.pass_score)
        self.assertAlmostEqual(scored.capacity_usd, 8_000, places=0)

    def test_live_mint_authority_alone_is_a_risk_not_a_trap(self):
        # A yield token or a bridged asset keeps its authority at the issuer; that is not a rug.
        scored = model.score_token(self.token, self.policy, self.clean_facts(mint_authority="AUTHaddr"))
        self.assertIn("mint_authority_live", {f.code for f in scored.flags})
        self.assertNotEqual(scored.verdict, "TRAP")

    def test_live_authority_over_concentrated_supply_is_a_trap(self):
        scored = model.score_token(
            self.token, self.policy, self.clean_facts(mint_authority="AUTHaddr", top10_share=90.0)
        )
        self.assertEqual(scored.verdict, "TRAP")
        self.assertIn("rug_setup", {f.code for f in scored.flags})

    def test_live_authority_with_a_thin_holder_base_is_a_trap(self):
        scored = model.score_token(
            self.token, self.policy, self.clean_facts(mint_authority="AUTHaddr", holders=300)
        )
        self.assertEqual(scored.verdict, "TRAP")
        self.assertIn("rug_setup", {f.code for f in scored.flags})

    def test_extreme_concentration_is_a_trap(self):
        scored = model.score_token(self.token, self.policy, self.clean_facts(top10_share=99.0))
        self.assertEqual(scored.verdict, "TRAP")
        self.assertIn("concentration_extreme", {f.code for f in scored.flags})

    def test_no_verified_data_is_not_a_result(self):
        scored = model.score_token(self.token, self.policy, None)
        self.assertEqual(scored.verdict, "UNVERIFIED")
        self.assertIsNone(scored.score)

    def test_missing_terms_renormalise_instead_of_scoring_zero(self):
        facts = self.clean_facts(gt_score=None, verified=None, has_social=None, holders=None)
        scored = model.score_token(self.token, self.policy, facts)
        self.assertIsNone(scored.terms["authenticity"])
        self.assertNotIn("authenticity", scored.weights_used)
        self.assertGreater(scored.score, 50)

    def test_thin_pool_is_penalised(self):
        scored = model.score_token(self.token, self.policy, self.clean_facts(reserve_usd=5_000))
        self.assertIn("thin_pool", {f.code for f in scored.flags})
        self.assertLess(scored.score, model.score_token(self.token, self.policy, self.clean_facts()).score)


class ScreenTest(unittest.TestCase):
    def test_tail_filter_and_ranking(self):
        policy = Policy()
        tokens = [
            model.Token("a", "TOP", "Top", "m1", 1.0, 9_000_000, 900_000, None, 12, 0, 0, 0,
                        None, -50.0, None, None, None, None, None, None, "solana"),
            model.Token("b", "TAIL", "Tail", "m2", 1.0, 300_000, 60_000, None, 800, 0, 0, 0,
                        None, -50.0, None, None, None, None, None, None, "solana"),
        ]
        scored = model.screen(tokens, policy, {})
        self.assertEqual([s.token.symbol for s in scored], ["TAIL"])
        self.assertEqual(scored[0].rank, 1)


if __name__ == "__main__":
    unittest.main()
