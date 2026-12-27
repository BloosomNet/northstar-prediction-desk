import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))
import main as bot  # noqa: E402


def market(slug="will-it-rain-in-june", yes=0.92, volume=50000, days=20, outcomes='["Yes", "No"]'):
    from datetime import datetime, timezone, timedelta
    end = datetime.now(timezone.utc) + timedelta(days=days)
    return {"slug": slug, "outcomes": outcomes,
            "outcomePrices": f'["{yes}", "{1 - yes}"]',
            "clobTokenIds": '["111", "222"]', "volume24hr": volume,
            "endDate": end.strftime("%Y-%m-%dT%H:%M:%SZ")}


class TestMapping(unittest.TestCase):
    def test_symbol_for(self):
        self.assertEqual(bot.symbol_for("will-it-rain", "YES"), "WILL_IT_RAIN_YES.POLYMARKET")
        self.assertEqual(bot.symbol_for("a-b-c", "NO"), "A_B_C_NO.POLYMARKET")

    def test_parse_json_list(self):
        self.assertEqual(bot.parse_json_list('["a"]'), ["a"])
        self.assertEqual(bot.parse_json_list(["a"]), ["a"])
        self.assertEqual(bot.parse_json_list("junk"), [])


class TestSelection(unittest.TestCase):
    def test_favorite_yes_picked(self):
        cands = bot.candidates_from_markets([market()], time.time())
        self.assertEqual(len(cands), 1)
        self.assertTrue(cands[0].symbol.endswith("_YES.POLYMARKET"))

    def test_favorite_no_picked(self):
        cands = bot.candidates_from_markets([market(yes=0.07)], time.time())
        self.assertEqual(len(cands), 1)
        self.assertTrue(cands[0].symbol.endswith("_NO.POLYMARKET"))
        self.assertAlmostEqual(cands[0].gamma_price, 0.93)

    def test_midrange_rejected(self):
        self.assertEqual(bot.candidates_from_markets([market(yes=0.55)], time.time()), [])

    def test_too_certain_rejected(self):
        self.assertEqual(bot.candidates_from_markets([market(yes=0.99)], time.time()), [])

    def test_low_volume_rejected(self):
        self.assertEqual(bot.candidates_from_markets([market(volume=100)], time.time()), [])

    def test_ending_soon_rejected(self):
        self.assertEqual(bot.candidates_from_markets([market(days=1)], time.time()), [])

    def test_non_yes_no_rejected(self):
        m = market(outcomes='["Lakers", "Celtics"]')
        self.assertEqual(bot.candidates_from_markets([m], time.time()), [])


class TestCounter(unittest.TestCase):
    def test_max_tagged_counter(self):
        orders = [{"client_order_id": "mf1.0123abcd.3"},
                  {"client_order_id": "mf1.0123abcd.7"},
                  {"client_order_id": "mf1.deadbeef.99"},
                  {"client_order_id": "mf1:bindnonce"},
                  {"client_order_id": None}, {}]
        self.assertEqual(bot.max_tagged_counter(orders, "0123abcd"), 7)
        self.assertEqual(bot.max_tagged_counter([], "0123abcd"), 0)


class TestRank(unittest.TestCase):
    def test_tight_spread_ranks_higher(self):
        a = bot.Candidate("A_YES.POLYMARKET", "1", 0.9, 50000, 0, mid=0.9, spread=0.005)
        b = bot.Candidate("B_YES.POLYMARKET", "2", 0.9, 50000, 0, mid=0.9, spread=0.02)
        self.assertGreater(a.rank_score, b.rank_score)


if __name__ == "__main__":
    unittest.main()
