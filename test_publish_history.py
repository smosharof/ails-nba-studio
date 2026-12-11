"""Offline regression checks for weekly publication. Run: python3 -I test_publish_history.py."""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import layer2


class PublishHistoryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("ATTACH DATABASE ':memory:' AS nba")
        for table in ("recommendations_history", "recommendations_final"):
            columns = ", ".join(layer2.OUT_COLS)
            self.db.execute(f"CREATE TABLE nba.{table} ({columns})")
        # SQLite uses TEXT for BigQuery STRING. Exercise the actual archive SQL.
        query = patch.object(layer2.common, "bq_query", side_effect=self.query)
        load = patch.object(layer2.common, "bq_load_df", side_effect=self.load)
        query.start()
        load.start()
        self.addCleanup(query.stop)
        self.addCleanup(load.stop)

    def query(self, sql):
        self.db.executescript(sql.replace("AS STRING", "AS TEXT"))

    def load(self, frame, table):
        with self.db:
            self.db.execute(f"DELETE FROM nba.{table}")
            self.db.executemany(f"INSERT INTO nba.{table} (hcp_id, scoring_week, final_channel) VALUES (?,?,?)",
                                frame.itertuples(index=False, name=None))

    def publish(self, week, channel):
        frame = pd.DataFrame([("H100001", week, channel), ("H100002", week, "digital")],
                             columns=["hcp_id", "scoring_week", "final_channel"])
        layer2.publish(frame, refresh_view=False)

    def history(self):
        return self.db.execute("SELECT hcp_id, scoring_week, final_channel FROM nba.recommendations_history ORDER BY hcp_id").fetchall()

    def test_same_week_republish(self):
        self.publish("2026-06-22", "email")
        self.publish("2026-06-22", "call")
        self.assertEqual(self.history(), [])
        current = self.db.execute("SELECT final_channel FROM nba.recommendations_final WHERE hcp_id='H100001'").fetchone()
        self.assertEqual(current, ("call",))

    def test_advance_and_retry_after_failed_load(self):
        self.publish("2026-06-22", "email")
        self.publish("2026-06-22", "call")
        with patch.object(layer2.common, "bq_load_df", side_effect=RuntimeError("load failed")):
            with self.assertRaises(RuntimeError):
                self.publish("2026-06-29", "email")
        self.publish("2026-06-29", "email")
        self.publish("2026-06-29", "email")
        self.assertEqual(self.history(), [("H100001", "2026-06-22", "call"), ("H100002", "2026-06-22", "digital")])
        self.assertEqual(self.db.execute("SELECT DISTINCT scoring_week FROM nba.recommendations_final").fetchall(),
                         [("2026-06-29",)])


if __name__ == "__main__":
    unittest.main()
