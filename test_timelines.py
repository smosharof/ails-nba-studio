"""Separate timelines: outreach (calls, emails, digital), digital engagement and prescribing outcomes each move on their own
clock, so the fast ones are never held back by prescription results, which arrive later.

  - the weekly list and its contact limits use each HCP's newest week of contacts, whether or not its results are in
  - Gate 1 evaluates performance only on weeks whose prescription results have arrived
  - every model fit (first training, retrain, performance evaluation) skips rows whose results have not arrived
  - email opens and site visits follow their own latest month, not a fixed year

Offline (BigQuery stubbed; the fake applies the same "results arrived" filter the SQL asks for).
Run:  python3 -I test_timelines.py"""
import sys
sys.path.insert(0, ".")
import pandas as pd
import common
import data_dates as dd
import layer2
import performance
import workflow
PASSES, FAILS = 0, []
OUTCOME_KNOWN = "nbrx_2w IS NOT NULL"


def check(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


# Contacts are logged through Jul 6, but prescription results have only arrived through Jun 22.
TOUCH_LOG = pd.DataFrame({
    "hcp_id": ["H1"] * 4,
    "week": ["2026-06-15", "2026-06-22", "2026-06-29", "2026-07-06"],
    "nbrx_2w": [1, 0, None, None],
})


def has_outcome_filter(sql):
    return OUTCOME_KNOWN in sql


def fake_query(sql):
    """Stand-in for get_state's BigQuery calls on TOUCH_LOG. Applies the outcome filter only when the SQL asks for it."""
    rows = TOUCH_LOG[TOUCH_LOG.nbrx_2w.notna()] if has_outcome_filter(sql) else TOUCH_LOG
    if "FROM nba.recommendations" in sql:
        return [{"model_version": "v3-thru-2026-06-15", "scoring_week": "2026-07-06", "hcps": 1}]
    if "week > DATE '2026-06-15'" in sql:
        return [{"n": int((rows.week > "2026-06-15").sum())}]
    return [{"latest": rows.week.max(), "weeks": int(rows.week.nunique())}]


def main():
    # ---- retraining waits for results; contacts do not
    saved_q = common.bq_query
    common.bq_query = fake_query
    try:
        st = workflow.get_state()
    finally:
        common.bq_query = saved_q
    check("the latest outcome week is the last week WITH results, not the last week of contacts",
          st["latest_outcome_week"] == "2026-06-22", st)
    check("only weeks with results count as new for retraining", st["new_outcome_weeks"] == 1, st)
    # a week of contacts without results never reaches the evaluation: one week of results is no complete window
    saved_fit, saved_sim = workflow.base.fit_tlearner, workflow.active_simulation
    workflow.base.fit_tlearner = lambda df: (_ for _ in ()).throw(AssertionError("no model is fitted for an incomplete window"))
    workflow.active_simulation = lambda: None
    try:
        perf = workflow.evaluate_performance(st, df=TOUCH_LOG[TOUCH_LOG.nbrx_2w.notna()].assign(action="call"))
    finally:
        workflow.base.fit_tlearner, workflow.active_simulation = saved_fit, saved_sim
    g = workflow.gate1(st, perf)
    check("a week of contacts without results does not trigger a retrain", g["decision"] == "WAIT" and g["next_version"] is None, g)
    window = performance.classify_window(["2026-06-22", "2026-06-29"], {"n_rows": 900, "selected_contacts": 270, "n_treated": 60,
                                                                         "n_control": 60, "predicted_uplift": 1.0, "realized_uplift": 0.2})
    g2 = workflow.gate1({**st, "latest_outcome_week": "2026-06-29"}, performance.decide([window, {**window, "window_end": "2026-07-13"}], "2026-06-15"))
    check("a performance retrain goes through the last week with results", g2["decision"] == "RETRAIN" and g2["next_version"] == "v4-thru-2026-06-29", g2)

    # ---- the weekly list moves with contacts, not with results
    check("the list's contact history reads the newest week, with no wait for results",
          "ORDER BY week DESC" in layer2.INPUT_QUERIES["hist"] and not has_outcome_filter(layer2.INPUT_QUERIES["hist"]))
    scoring = open("03_baseline_uplift.py").read().split("def score_and_write", 1)[1].split("rec = pd.DataFrame", 1)[0]
    check("scoring picks each HCP's newest week of contacts, with no wait for results",
          "ORDER BY week DESC" in scoring and OUTCOME_KNOWN not in scoring and "OUTCOME_KNOWN" not in scoring, scoring)

    # ---- every model fit skips rows whose results have not arrived
    captured = []

    def fake_df(sql):
        captured.append(sql)
        return pd.DataFrame(columns=["hcp_id", "week", "action", "nbrx_2w"])
    saved = common.bq_df, common.bq_query, workflow.base.score_and_write
    common.bq_df, common.bq_query = fake_df, lambda sql: []        # no simulation is active
    workflow.base.score_and_write = lambda df, version, write_files=False: pd.DataFrame({"recommended_channel": []})
    try:
        workflow.retrain("2026-06-22", "v4-thru-2026-06-22")
        evaluated = workflow.evaluate_performance({"model_cutoff": "2026-06-15", "latest_outcome_week": "2026-06-22"})
    finally:
        common.bq_df, common.bq_query, workflow.base.score_and_write = saved
    check("retrain reads only rows with results", len(captured) == 2 and has_outcome_filter(captured[0]), captured[:1])
    check("the performance evaluation reads only rows with results", len(captured) == 2 and has_outcome_filter(captured[1]), captured[1:])
    check("...and with no unseen outcomes it waits instead of failing", evaluated["decision"] == "WAIT" and evaluated["error"] is None, evaluated)
    first_fit = open("03_baseline_uplift.py").read().split("def main", 1)[1].split("bq_csv(", 1)[1].split("\n", 1)[0]
    check("the first training run reads only rows with results", "OUTCOME_KNOWN" in first_fit, first_fit)
    check("one shared definition of 'results arrived'", getattr(workflow.base, "OUTCOME_KNOWN", None) == OUTCOME_KNOWN)
    # Every script that fits or evaluates on the training table must skip rows whose results have not arrived, the
    # evaluation scripts included (a late week would otherwise break or skew them). Found by reading the source, so a
    # new script that forgets the filter fails here.
    import re
    query = r"FROM nba\.uplift_train WHERE is_randomized"
    scripts = ("03_baseline_uplift.py", "04_budgeted_eval.py", "06_evaluation.py", "workflow.py")
    unfiltered = []
    for name in scripts:
        text = open(name).read()
        for m in re.finditer(query, text):
            if "OUTCOME_KNOWN" not in text[m.start():m.start() + 90]:
                unfiltered.append((name, text[m.start():m.start() + 70]))
    check("every script that reads randomized training rows skips rows without results", not unfiltered, unfiltered)
    check("...and the scan really finds the queries (03, 04, 06 and the one shared by retrain and the evaluation in workflow)",
          sum(len(re.findall(query, open(n).read())) for n in scripts) == 4)

    # ---- email opens and site visits follow their own latest month
    eng = layer2.INPUT_QUERIES["eng"]
    window = getattr(dd, "ENGAGEMENT_WINDOW", "")
    check("engagement in the reasons uses the rolling window, not a fixed year", window and window in eng and "'2026'" not in eng, eng)
    check("the window ends at the latest month that HAS engagement data, not at the prescription date",
          "emails_sent IS NOT NULL OR web_visits IS NOT NULL" in window and OUTCOME_KNOWN not in window
          and "raw_touch_log" not in window, window)
    check("the window is 12 months", getattr(dd, "ENGAGEMENT_MONTHS", None) == 12 and "INTERVAL 12 MONTH" in window, window)
    check("the columns say what they hold", "AS open_rate_12m" in eng and "AS web_visits_mo_12m" in eng, eng)
    check("the model's own training guard is unchanged (features stay before 2026)",
          "WHERE month <= '2025-12'" in open("02_build_features.sql").read())

    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
