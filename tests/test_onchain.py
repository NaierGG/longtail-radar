"""Two sources, one verdict: the merge rules that decide what a row is allowed to say."""

import unittest

from radar import model, onchain


def facts(**fields):
    base = dict(mint="Mint", source="coingecko-onchain", fetched_at="2026-12-12T00:00:00Z")
    base.update(fields)
    return model.ChainFacts(**base)


class MergeTest(unittest.TestCase):
    def test_authority_states_are_three_not_two(self):
        self.assertEqual(onchain._state(None), "unknown")
        self.assertEqual(onchain._state("revoked"), "revoked")
        self.assertEqual(onchain._state("SomeAddress"), "live")

    def test_geckoterminal_no_means_revoked(self):
        self.assertEqual(onchain._authority("no"), "revoked")
        self.assertEqual(onchain._authority("yes"), "live")
        self.assertEqual(onchain._authority("9abc"), "9abc")
        self.assertIsNone(onchain._authority(None))

    def test_both_live_keeps_the_address_not_the_word(self):
        merged = onchain.merge(facts(mint_authority="live"), facts(mint_authority="AuthAddr111"))
        self.assertEqual(merged.mint_authority, "AuthAddr111")
        self.assertFalse(merged.checks)

    def test_real_disagreement_is_recorded_and_read_as_live(self):
        merged = onchain.merge(facts(mint_authority="revoked"), facts(mint_authority="AuthAddr111"))
        self.assertEqual(merged.mint_authority, "live")
        self.assertTrue(any("mint-authority disagreement" in c for c in merged.checks))

    def test_unknown_side_never_counts_as_disagreement(self):
        merged = onchain.merge(facts(mint_authority=None), facts(mint_authority="AuthAddr111"))
        self.assertEqual(merged.mint_authority, "AuthAddr111")
        self.assertFalse([c for c in merged.checks if "disagreement" in c])

    def test_second_source_fills_what_the_first_lacked(self):
        merged = onchain.merge(
            facts(gt_score=80.0, holders=1000),
            facts(reserve_usd=250_000.0, volume_24h_onchain=50_000.0),
        )
        self.assertEqual(merged.reserve_usd, 250_000.0)
        self.assertEqual(merged.gt_score, 80.0)
        self.assertEqual(merged.holders, 1000)

    def test_supply_drift_is_a_check_not_a_crash(self):
        merged = onchain.merge(facts(supply=1_000_000.0), facts(supply=2_000_000.0))
        self.assertTrue(any("supply drift" in c for c in merged.checks))

    def test_a_failed_cross_check_keeps_the_primary(self):
        merged = onchain.merge(facts(gt_score=70.0), facts(error="rpc down"))
        self.assertEqual(merged.gt_score, 70.0)
        self.assertTrue(any("cross-check failed" in c for c in merged.checks))

    def test_primary_failure_falls_back_cleanly(self):
        merged = onchain.merge(facts(error="404"), facts(mint_authority="revoked", supply=10.0))
        self.assertEqual(merged.mint_authority, "revoked")
        self.assertEqual(merged.source, "coingecko-onchain")


class ChainFactsTest(unittest.TestCase):
    def test_revoked_is_not_live(self):
        self.assertFalse(facts(mint_authority="revoked").mint_live)
        self.assertFalse(facts(mint_authority=None).mint_live)
        self.assertTrue(facts(mint_authority="Addr").mint_live)


if __name__ == "__main__":
    unittest.main()
