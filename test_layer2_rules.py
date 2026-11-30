"""Offline consent and frequency rules. Run: python3 -I test_layer2_rules.py."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import layer2


def row(**overrides: object) -> SimpleNamespace:
    values = dict(email_consent=1, calls_4w=0, emails_4w=0, digital_4w=0, last_action="none")
    values.update(overrides)
    return SimpleNamespace(**values)


class BlockedChannelsTests(unittest.TestCase):
    def test_withdrawn_consent_blocks_email(self) -> None:
        self.assertEqual(layer2.blocked_channels(row(email_consent=0))["email"], "no email consent")

    def test_consented_email_below_cap_is_allowed(self) -> None:
        self.assertNotIn("email", layer2.blocked_channels(row(emails_4w=1)))

    def test_email_frequency_cap(self) -> None:
        self.assertIn("frequency cap", layer2.blocked_channels(row(emails_4w=2))["email"])

    def test_back_to_back_email_is_blocked(self) -> None:
        self.assertIn("back-to-back", layer2.blocked_channels(row(last_action="email"))["email"])

    def test_call_cap_does_not_block_email(self) -> None:
        blocked = layer2.blocked_channels(row(calls_4w=2))
        self.assertIn("frequency cap", blocked["call"])
        self.assertNotIn("email", blocked)

    def test_no_rules_block_empty_history_with_consent(self) -> None:
        self.assertEqual(layer2.blocked_channels(row()), {})


class ReadInputsTests(unittest.TestCase):
    def inputs(self, stale_consent: bool = False) -> tuple[pd.DataFrame, list[str]]:
        """Return merged inputs from table-specific fixtures, recording every query."""
        rec = pd.DataFrame({"hcp_id": ["H1001"], "recommended_channel": ["email"]})
        if stale_consent:
            rec["email_consent"] = 1
        frames = {
            "nba.recommendations": rec,
            "nba.uplift_train": pd.DataFrame({
                "hcp_id": ["H1001"], "calls_4w": [0], "emails_4w": [0], "digital_4w": [0],
                "last_action": ["none"], "weeks_since_call": [5], "segment": ["Core"],
            }),
            "nba.raw_hcp_segments": pd.DataFrame({"hcp_id": ["H1001"], "email_consent": [0]}),
            "nba.raw_hcp_master": pd.DataFrame({"hcp_id": ["H1001"], "region": ["East"]}),
            "nba.raw_hcp_monthly": pd.DataFrame({"hcp_id": ["H1001"], "open_rate_2025": [0.5]}),
            "nba.raw_channel_affinity": pd.DataFrame({"hcp_id": ["H1001"], "top_affinity": ["email"]}),
        }
        queries: list[str] = []

        def bq_df(sql: str) -> pd.DataFrame:
            queries.append(sql)
            for table, frame in frames.items():
                if f"FROM {table} " in sql or sql.endswith(f"FROM {table}"):
                    return frame.copy()
            raise AssertionError(f"Unexpected query: {sql}")

        with patch.object(layer2.common, "bq_df", side_effect=bq_df):
            return layer2.read_inputs(), queries

    def test_live_consent_overrides_stale_recommendation(self) -> None:
        merged, _ = self.inputs(stale_consent=True)
        self.assertEqual(merged.email_consent.tolist(), [0])
        self.assertEqual(merged.hcp_id.tolist(), ["H1001"])

    def test_recommendation_without_consent_uses_live_value(self) -> None:
        merged, _ = self.inputs()
        self.assertEqual(merged.email_consent.tolist(), [0])

    def test_consent_query_reads_raw_segments_only(self) -> None:
        _, queries = self.inputs()
        consent_queries = [sql for sql in queries if "email_consent" in sql]
        self.assertEqual(len(consent_queries), 1)
        self.assertIn("nba.raw_hcp_segments", consent_queries[0])
        self.assertNotIn("uplift_train", consent_queries[0])


if __name__ == "__main__":
    unittest.main()
