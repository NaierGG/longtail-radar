"""The client's cache rules: the same response replays across API tiers, offline never dials out."""

import json
import tempfile
import unittest
from pathlib import Path

from radar import cg


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.free = cg.CoinGecko(api_key=None, tier="none", cache_dir=self.tmp, min_interval=0)
        self.paid = cg.CoinGecko(api_key="k", tier="analyst", cache_dir=self.tmp, min_interval=0)

    def _seed(self, client, payload):
        body = {"url": "ignored", "fetched_at": "2026-12-12T00:00:00Z", "status": 200, "data": payload}
        path = client._cache_path(client.base + "/coins/markets?vs_currency=usd")
        path.write_text(json.dumps(body), encoding="utf-8")

    def test_cache_key_ignores_the_api_host(self):
        self._seed(self.paid, [{"id": "x"}])
        answer = self.free.get("/coins/markets", {"vs_currency": "usd"})
        self.assertTrue(answer.cached)
        self.assertEqual(answer.data, [{"id": "x"}])

    def test_offline_without_a_cache_raises_instead_of_dialling(self):
        offline = cg.CoinGecko(api_key=None, cache_dir=self.tmp, offline=True, min_interval=0)
        with self.assertRaises(cg.CoinGeckoError):
            offline.get("/coins/whatever")

    def test_provenance_records_every_answer(self):
        self._seed(self.paid, [{"id": "x"}])
        self.free.get("/coins/markets", {"vs_currency": "usd"}, label="markets")
        calls = self.free.provenance.as_list()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["label"], "markets")
        self.assertEqual(calls[0]["source"], "cache")


if __name__ == "__main__":
    unittest.main()
