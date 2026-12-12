"""Policy loading: a config file tunes the gate, and a broken or missing one falls back."""

import json
import tempfile
import unittest
from pathlib import Path

from radar.policy import Policy


class PolicyTest(unittest.TestCase):
    def test_defaults_are_the_demo_values(self):
        policy = Policy()
        self.assertEqual(policy.pass_score, 68.0)
        self.assertIn("rug_setup", policy.hard_flags)
        self.assertNotIn("mint_authority_live", policy.hard_flags)  # live authority alone is a risk
        self.assertGreater(policy.w_safety, policy.w_market)

    def test_config_overrides_a_threshold(self):
        tmp = Path(tempfile.mkdtemp()) / "policy.json"
        tmp.write_text(json.dumps({"pass_score": 80, "tail_rank_min": 500, "hard_flags": ["honeypot"]}))
        policy = Policy.load(tmp)
        self.assertEqual(policy.pass_score, 80.0)
        self.assertEqual(policy.tail_rank_min, 500)
        self.assertEqual(policy.hard_flags, ("honeypot",))
        self.assertEqual(policy.w_safety, Policy().w_safety)

    def test_missing_file_is_not_a_crash(self):
        self.assertEqual(Policy.load("/nonexistent/policy.json").pass_score, 68.0)

    def test_unknown_keys_are_kept_aside(self):
        tmp = Path(tempfile.mkdtemp()) / "policy.json"
        tmp.write_text(json.dumps({"my_note": "hello"}))
        self.assertEqual(Policy.load(tmp).extra, {"my_note": "hello"})


if __name__ == "__main__":
    unittest.main()
