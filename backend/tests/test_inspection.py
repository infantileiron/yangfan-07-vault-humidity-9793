"""Tests for the sampling plan, signing reuse and backfill comparison."""

import unittest

from src.business.inspection import build_plan, compare

ROWS = [
    {"sample_id": "A", "room": "A", "forecast_rh": 70, "ridge_rh": 70, "baseline_rh": 61, "disposition": "优先除湿巡查"},
    {"sample_id": "B", "room": "B", "forecast_rh": 64, "ridge_rh": 64, "baseline_rh": 63, "disposition": "优先除湿巡查"},
    {"sample_id": "C", "room": "C", "forecast_rh": 50, "ridge_rh": 50, "baseline_rh": 50, "disposition": "常规巡查"},
    {"sample_id": "D", "room": "D", "forecast_rh": 48, "ridge_rh": 48, "baseline_rh": 49, "disposition": "常规巡查"},
    {"sample_id": "E", "room": "E", "forecast_rh": 49, "ridge_rh": 49, "baseline_rh": 48, "disposition": "常规巡查"},
    {"sample_id": "F", "room": "F", "forecast_rh": 47, "ridge_rh": 47, "baseline_rh": 47, "disposition": "常规巡查"},
]


def readings_for(plan, wet=()):
    values = {item["sample_id"]: 45.0 for item in plan["items"]}
    values.update({sample: 66.0 for sample in wet})
    return values


class PlanTest(unittest.TestCase):
    def test_priority_rooms_all_reviewed_others_sampled(self):
        plan = build_plan(ROWS, 62, "ridge", "run-1", 2)
        priority = [item for item in plan["items"] if item["priority"]]
        self.assertEqual({item["room"] for item in priority}, {"A", "B"})
        regular = [item for item in plan["items"] if not item["priority"]]
        self.assertEqual(len(regular), 2)
        self.assertAlmostEqual(plan["chance"], 2 / 4)
        for item in regular:
            self.assertAlmostEqual(item["chance"], 0.5)

    def test_same_run_redraws_identical_list(self):
        first = build_plan(ROWS, 62, "ridge", "run-1", 2)
        second = build_plan(ROWS, 62, "ridge", "run-1", 2)
        self.assertEqual(first["items"], second["items"])
        self.assertEqual(first["chance"], second["chance"])

    def test_short_pool_falls_back_to_all(self):
        plan = build_plan(ROWS, 62, "ridge", "run-2", 10)
        self.assertEqual(plan["chance"], 1.0)
        self.assertEqual(plan["sample_rooms"], plan["others_total"])
        self.assertIn("全部纳入复查", plan["rule"])

    def test_no_priority_rooms_still_samples_regular(self):
        plan = build_plan(ROWS, 90, "ridge", "run-3", 2)
        self.assertEqual(plan["priority_total"], 0)
        self.assertEqual(plan["sample_rooms"], 2)
        self.assertAlmostEqual(plan["chance"], 2 / 6, places=5)
        self.assertIn("没有优先巡查库房", plan["rule"])


class CompareTest(unittest.TestCase):
    def plan(self):
        return build_plan(ROWS, 62, "ridge", "run-1", 2)

    def test_missing_reading_rejected(self):
        plan = self.plan()
        values = readings_for(plan)
        values.pop(plan["items"][0]["sample_id"])
        with self.assertRaises(ValueError):
            compare(ROWS, plan, values, 62, "ridge")

    def test_stranger_reading_rejected(self):
        plan = self.plan()
        values = readings_for(plan)
        values["Z"] = 60.0
        with self.assertRaises(ValueError):
            compare(ROWS, plan, values, 62, "ridge")

    def test_chance_expansion_counts_both_forecasts(self):
        # Baseline-only plan: A is regular (baseline 61) while ridge flags it at 70.
        # Draw A and measure it wet: only the baseline forecast missed it, and the
        # miss stands for 1/chance - 1 more rooms that were never measured.
        plan = build_plan(ROWS, 62, "baseline", "run-5", 2)
        self.assertIn("A", {item["sample_id"] for item in plan["items"] if not item["priority"]})
        values = readings_for(plan, wet=["A", "B"])
        outcome = compare(ROWS, plan, values, 62, "baseline")
        self.assertEqual(outcome["methods"]["ridge"]["known_misses"], 0)
        self.assertEqual(outcome["methods"]["baseline"]["known_misses"], 1)
        scale = 1 / plan["chance"] - 1
        self.assertAlmostEqual(outcome["methods"]["baseline"]["expanded_misses"], scale, places=2)
        self.assertAlmostEqual(outcome["methods"]["baseline"]["missed_estimate"], 1 + scale, places=2)

    def test_missed_share_is_of_all_rooms(self):
        plan = build_plan(ROWS, 62, "baseline", "run-5", 2)
        outcome = compare(ROWS, plan, readings_for(plan, wet=["A", "B"]), 62, "baseline")
        self.assertAlmostEqual(outcome["methods"]["ridge"]["missed_share"], 0.0)
        # The 3 regular rooms left unmeasured are the only possible ridge misses
        # beyond those already seen, so the worst case is 0 known + 3 unseen.
        self.assertEqual(outcome["methods"]["ridge"]["upper"], 3)

    def test_ambiguous_keeps_issued_choice(self):
        plan = self.plan()
        outcome = compare(ROWS, plan, readings_for(plan, wet=["A"]), 62, "ridge")
        self.assertIsNone(outcome["decision"]["winner"])
        self.assertEqual(outcome["decision"]["method_key"], "ridge")
        self.assertFalse(outcome["decision"]["changed"])
        self.assertEqual(outcome["decision"]["issued_method"], "滞后岭回归")

    def test_clear_win_switches(self):
        # Every room is measured, so the bands collapse to exact counts and the
        # forecast with fewer misses is decisive even though it was not issued.
        rows = ROWS[:3]
        plan = build_plan(rows, 62, "baseline", "run-9", 5)
        self.assertEqual(plan["chance"], 1.0)
        self.assertEqual(plan["items"][0]["sample_id"], "A")
        values = readings_for(plan, wet=["A", "B", "C"])
        outcome = compare(rows, plan, values, 62, "baseline")
        self.assertEqual(outcome["methods"]["ridge"]["known_misses"], 1)
        self.assertEqual(outcome["methods"]["baseline"]["known_misses"], 2)
        self.assertEqual(outcome["decision"]["winner"], "ridge")
        self.assertTrue(outcome["decision"]["changed"])
        self.assertEqual(outcome["decision"]["method_key"], "ridge")


class ExportKeysTest(unittest.TestCase):
    def test_result_columns_include_both_forecasts(self):
        from src.business.profile import PROFILE
        keys = {column["key"] for column in PROFILE["result_columns"]}
        self.assertIn("ridge_rh", keys)
        self.assertIn("baseline_rh", keys)


if __name__ == "__main__":
    unittest.main()
