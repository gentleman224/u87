import datetime as dt
import unittest

from tribody.routing import evaluate_gate_budget


class AdvisorTiers(unittest.TestCase):
    def budget(self, pct, cap=6):
        now = dt.datetime(2026, 12, 23, tzinfo=dt.timezone.utc)
        records = [{"at": (now - dt.timedelta(minutes=m)).isoformat()} for m in (1, 200, 301)]
        config = {"routing": {"advisor_breaker_threshold_pct": 20},
                  "advisor_gates": {"normal_limit": cap}}
        return evaluate_gate_budget({"advisor": {"remaining_pct": pct}}, records, config, now)

    def test_rolling_tiers(self):
        for pct, limit in [(100, 6), (75.1, 6), (70, 6), (69.99, 4), (40, 4),
                           (39.99, 2), (20, 2), (19.99, 0), (0, 0), (None, 2)]:
            with self.subTest(pct=pct):
                budget = self.budget(pct)
                self.assertEqual(budget["limit"], limit)
                self.assertEqual(budget["used"], 2)
                self.assertEqual(budget["remaining"], max(0, limit - 2))

    def test_custom_ceiling(self):
        for pct in (25, 50, 75):
            self.assertEqual(self.budget(pct, 1)["limit"], 1)
            self.assertEqual(self.budget(pct, 0)["limit"], 0)
