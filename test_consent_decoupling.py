"""Offline checks that Layer 1 never sees consent, and that evaluation applies the live consent rule.
Run: python3 -I test_consent_decoupling.py."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import workflow

base = workflow.base


class Layer1ConsentTests(unittest.TestCase):
    def test_matrix_needs_no_consent_column(self) -> None:
        self.assertNotIn("email_consent", base.NUM)
        df = pd.DataFrame({col: [0.0, 1.0] for col in base.NUM})
        for col in base.CAT:
            df[col] = ["a", "b"]
        matrix, _ = base.make_matrix(df)
        self.assertEqual(matrix.shape, (2, len(base.NUM) + len(base.CAT)))
        self.assertNotIn("email_consent", matrix.columns)

    def test_choose_selects_highest_uplift_including_email(self) -> None:
        up = pd.DataFrame({"uplift_call": [0.1, 0.4], "uplift_email": [0.8, 0.2],
                           "uplift_digital": [0.3, 0.9]}, index=[7, 9])
        channels, uplift = base.choose(up)
        self.assertEqual(channels.to_dict(), {7: "email", 9: "digital"})
        self.assertEqual(uplift.tolist(), [0.8, 0.9])
        self.assertEqual(up.columns.tolist(), ["uplift_call", "uplift_email", "uplift_digital"])

    def test_choose_returns_none_for_nonpositive_uplift(self) -> None:
        up = pd.DataFrame({"uplift_call": [-0.1, 0.0], "uplift_email": [-0.2, -0.2],
                           "uplift_digital": [-0.3, -0.3]})
        channels, uplift = base.choose(up)
        self.assertEqual(channels.tolist(), ["none", "none"])
        self.assertEqual(uplift.tolist(), [0.0, 0.0])

    def test_scoring_without_consent_does_not_write_consent(self) -> None:
        latest = pd.DataFrame({
            "hcp_id": [f"H100{i}" for i in range(5)], "week": ["2026-06-29"] * 5,
            "h_glucoren_share": np.arange(5) / 10, "h_market_trx_mo": np.arange(5) + 100,
            "trailing_nbrx_wk": np.arange(5) + 1, "pct_medicare": np.arange(5) / 10,
            "years_in_practice": np.arange(5) + 10, "glucoren_reject_rate": np.arange(5) / 100,
        })
        up = pd.DataFrame({"uplift_call": [0.1] * 5, "uplift_email": [0.8] * 5,
                           "uplift_digital": [0.2] * 5})
        with patch.object(base, "fit_tlearner", return_value=({}, None)), \
                patch.object(base, "bq_csv", return_value=latest), \
                patch.object(base, "predict_uplift", return_value=up), \
                patch.object(base, "KMeans") as kmeans, \
                patch.object(base.common, "bq_load_df") as load:
            kmeans.return_value.fit_predict.return_value = np.arange(5)
            rec = base.score_and_write(pd.DataFrame(), model_version="test", write_files=False)
        self.assertNotIn("email_consent", rec.columns)
        self.assertEqual(rec.recommended_channel.tolist(), ["email"] * 5)
        self.assertEqual(rec.expected_uplift.tolist(), [0.8] * 5)
        pd.testing.assert_frame_equal(load.call_args.args[0], rec)
        self.assertEqual(load.call_args.args[1], "recommendations")

    def _evaluate(self, consent):
        """The performance evaluation of a model trained through 2026-06-01 on one two-week window of 500 rows."""
        n = 500
        df = pd.DataFrame({"hcp_id": ["H1001"] * (n + 1), "week": ["2026-06-01"] + ["2026-06-08"] * (n // 2) + ["2026-06-15"] * (n // 2),
                           "action": ["email"] + ["email", "none"] * (n // 2), "nbrx_2w": [1.0] + [1.0, 0.0] * (n // 2)})
        up = lambda models, enc, rows: pd.DataFrame({"uplift_call": np.full(len(rows), 0.1), "uplift_email": np.full(len(rows), 0.8),  # noqa: E731
                                                     "uplift_digital": np.full(len(rows), 0.2)})
        with patch.object(workflow.common, "bq_df", return_value=df) as query, \
                patch.object(workflow, "active_simulation", return_value=None), \
                patch.object(base, "fit_tlearner", return_value=({}, None)), \
                patch.object(base, "predict_uplift", side_effect=up), \
                patch.object(base, "live_consent", side_effect=lambda ids: np.full(len(ids), consent)):
            perf = workflow.evaluate_performance({"model_cutoff": "2026-06-01", "latest_outcome_week": "2026-06-15"})
        return perf["windows"][0], query

    def test_evaluation_scores_email_for_consenting_hcps(self) -> None:
        window, query = self._evaluate(1)
        self.assertNotIn("email_consent", query.call_args.args[0])
        self.assertEqual(window["n_rows"], 500)
        self.assertEqual(window["selected_contacts"], 150)
        self.assertAlmostEqual(window["predicted_uplift"], 0.8)
        self.assertAlmostEqual(window["realized_uplift"], 2.0)

    def test_evaluation_applies_the_consent_rule_like_layer2(self) -> None:
        # Nobody consents: the policy Layer 2 would execute never emails, so the next-best channel (digital, 0.2) is judged.
        window, _ = self._evaluate(0)
        self.assertAlmostEqual(window["predicted_uplift"], 0.2)
        self.assertEqual(window["realized_uplift"], 0.0)


class ConsentRuleInEvaluationTests(unittest.TestCase):
    def test_live_consent_reads_the_source_table_and_treats_missing_as_no_consent(self) -> None:
        src = pd.DataFrame({"hcp_id": ["H1", "H2"], "email_consent": [1, 0]})
        with patch.object(base.common, "bq_df", return_value=src) as query:
            got = base.live_consent(pd.Series(["H2", "H1", "H9"]))
        self.assertIn("nba.raw_hcp_segments", query.call_args.args[0])
        self.assertEqual(got.tolist(), [0, 1, 0])

    def test_apply_consent_rules_out_email_only_where_consent_is_missing(self) -> None:
        up = pd.DataFrame({"uplift_call": [0.1, 0.1], "uplift_email": [0.8, 0.8], "uplift_digital": [0.2, 0.2]})
        masked = base.apply_consent(up, [1, 0])
        self.assertEqual(masked.uplift_email.tolist()[0], 0.8)
        self.assertEqual(masked.uplift_email.tolist()[1], -np.inf)
        self.assertEqual(up.uplift_email.tolist(), [0.8, 0.8], "the input is not changed")
        channels, _ = base.choose(masked)
        self.assertEqual(channels.tolist(), ["email", "digital"])

    def test_the_scripts_no_longer_read_consent_from_the_training_table(self) -> None:
        for name in ("04_budgeted_eval.py", "06_evaluation.py"):
            text = (Path(__file__).resolve().parent / name).read_text()
            self.assertNotIn('df["email_consent"]', text, name)
            self.assertIn("base.live_consent", text, name)


if __name__ == "__main__":
    unittest.main()
