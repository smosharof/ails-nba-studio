"""Offline Layer 1 and demo consent regressions. Run: python3 -I test_consent_decoupling.py."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo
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

    def test_drift_check_without_consent_scores_email(self) -> None:
        df = pd.DataFrame({"hcp_id": ["H1001"] * 501,
                           "week": ["2026-06-01"] + ["2026-06-08"] * 500,
                           "action": ["email"] * 501, "nbrx_2w": [1.0] * 501})
        up = pd.DataFrame({"uplift_call": np.full(500, 0.1), "uplift_email": np.full(500, 0.8),
                           "uplift_digital": np.full(500, 0.2)})
        with patch.object(workflow.common, "bq_df", return_value=df) as query, \
                patch.object(base, "fit_tlearner", return_value=({}, None)), \
                patch.object(base, "predict_uplift", return_value=up):
            result = workflow.drift_check("2026-06-01")
        self.assertNotIn("email_consent", query.call_args.args[0])
        self.assertEqual(result["n_new_rows"], 500)
        self.assertEqual(result["selected_contacts"], 150)
        self.assertEqual(result["predicted_uplift_per_contact"], 0.8)
        self.assertEqual(result["realized_uplift_per_contact"], 4.0)


class DemoConsentTests(unittest.TestCase):
    def test_withdrawal_publishes_layer2_without_training_or_refresh(self) -> None:
        out = pd.DataFrame({"hcp_id": ["H1001"]})
        meta = {"claim_source": "cached reference"}
        summary = {"contacts": 1, "substituted": 1}
        operations = Mock()
        with patch.object(demo, "ensure_tables"), patch.object(demo, "_check_hcp"), \
                patch.object(demo.common, "bq_query", side_effect=[[{"email_consent": 1}], []]) as query, \
                patch.object(demo, "_log_change", return_value="change1") as log, \
                patch.object(demo.layer2, "compute", return_value=(out, meta)) as compute, \
                patch.object(demo.layer2, "publish") as publish, \
                patch.object(demo.layer2, "summarize", return_value=summary) as summarize, \
                patch.object(workflow, "refresh_features") as refresh, \
                patch.object(workflow, "retrain") as retrain:
            for name, operation in (("query", query), ("log", log), ("compute", compute),
                                    ("publish", publish), ("summarize", summarize)):
                operations.attach_mock(operation, name)
            result = demo.inject_consent_withdrawal("H1001")
            self.assertEqual(result["layer2"], summary)
            self.assertEqual(result["change_id"], "change1")
            self.assertIn("UPDATE nba.raw_hcp_segments SET email_consent = 0", query.call_args.args[0])
            self.assertEqual(operations.mock_calls[-4:], [
                call.log("consent", "H1001", {"email_consent_before": 1}),
                call.compute(), call.publish(out), call.summarize(out, meta),
            ])
            refresh.assert_not_called()
            retrain.assert_not_called()

    def test_already_withdrawn_consent_does_not_publish(self) -> None:
        with patch.object(demo, "ensure_tables"), patch.object(demo, "_check_hcp"), \
                patch.object(demo.common, "bq_query", return_value=[{"email_consent": 0}]) as query, \
                patch.object(demo.layer2, "compute") as compute, \
                patch.object(demo.layer2, "publish") as publish:
            with self.assertRaisesRegex(ValueError, "already has no email consent"):
                demo.inject_consent_withdrawal("H1001")
            self.assertEqual(query.call_count, 1)
            compute.assert_not_called()
            publish.assert_not_called()


if __name__ == "__main__":
    unittest.main()
