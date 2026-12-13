"""data_dates.py: what period each insight's data covers and how often it refreshes, and that the list, the CSV and the
chat all carry it. Offline (BigQuery and Gemini are stubbed). Run:  python3 -I test_data_dates.py"""
import csv
import io
import re
import sys
sys.path.insert(0, ".")
import data_dates as dd
PASSES, FAILS = 0, []


def check(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


PROD = {"touches_to": "2026-06-29", "outcomes_to": "2026-06-29", "eng_from": "2025-07", "eng_to": "2026-06", "mv": "v3-thru-2026-06-29"}


def stub(rows=None, boom=False):
    sqls = []

    def fake(sql):
        sqls.append(sql)
        if boom:
            raise RuntimeError("BigQuery is down")
        return rows if rows is not None else [PROD]
    dd.common.bq_query = fake
    return sqls


def main():
    # the dates come from the data, in one read-only query
    sqls = stub()
    a = dd.as_of()
    check("one read-only query", len(sqls) == 1 and sqls[0].lstrip().startswith("SELECT") and not re.search(r"INSERT|DELETE|UPDATE|CREATE", sqls[0]), sqls)
    check("four sources, fastest first, in a fixed order", [s["source"] for s in a["sources"]] ==
          ["Your recent contacts (calls, emails, digital)", "Email opens and website visits", "Prescription results", "Priority order"], a)
    t, e, x, r = a["sources"]
    check("touches: the 4 weeks the reason counts, ending at the latest touch week", t["period"] == "Last 4 weeks, up to Jun 29, 2026" and t["refresh"] == "Updated weekly", t)
    check("engagement: the 12 months the reason averages over", e["period"] == "Last 12 months, Jul 2025 to Jun 2026" and e["refresh"] == "Updated monthly", e)
    check("prescription results: the last week with results, and that they arrive after contacts",
          x["period"] == "For contacts up to Jun 29, 2026" and x["refresh"] == "Updated weekly, arrive after contacts", x)
    check("priority order: the model's outcome cutoff and when it is retrained, in a rep's words", r["period"] == "Based on results up to Jun 29, 2026"
          and r["refresh"] == "Retrained when measured performance drops", r)
    check("the line joins every source with its period and refresh", a["line"] ==
          "Your recent contacts (calls, emails, digital): Last 4 weeks, up to Jun 29, 2026 (updated weekly) · "
          "Email opens and website visits: Last 12 months, Jul 2025 to Jun 2026 (updated monthly) · "
          "Prescription results: For contacts up to Jun 29, 2026 (updated weekly, arrive after contacts) · "
          "Priority order: Based on results up to Jun 29, 2026 (retrained when measured performance drops)", a["line"])

    # the query reads the same data the reasons were built from
    q = sqls[0]
    check("touch dates come from the touch log the reasons use", "FROM nba.uplift_train" in q)
    check("engagement dates use the same window as Layer 2", dd.ENGAGEMENT_WINDOW in q, q)
    touches_sql = q.split("AS touches_to")[0].rsplit("(SELECT", 1)[1]
    outcomes_sql = q.split("AS outcomes_to")[0].rsplit("(SELECT", 1)[1]
    check("the contacts date does not wait for results", "nbrx_2w" not in touches_sql, touches_sql)
    check("the results date counts only weeks whose results arrived",
          "FROM nba.raw_touch_log" in outcomes_sql and "nbrx_2w IS NOT NULL" in outcomes_sql, outcomes_sql)
    check("the model version comes from the published table", "FROM nba.recommendations_final" in q)

    # the constants cannot drift from the code they describe
    src = open("layer2.py").read()
    check("Layer 2 averages engagement over the same window", "data_dates.ENGAGEMENT_WINDOW" in src)
    import workflow
    check("no week-count retrain rule is claimed any more: Gate 1 retrains on measured performance",
          not hasattr(dd, "RETRAIN_AFTER_WEEKS") and not hasattr(workflow, "MIN_NEW_WEEKS"))

    # each clock moves on its own: contacts ahead of results, engagement on its own month, model behind both
    stub([{"touches_to": "2026-07-06", "outcomes_to": "2026-06-22", "eng_from": "2025-08", "eng_to": "2026-07", "mv": "v4-thru-2026-06-15"}])
    t2, e2, x2, r2 = dd.as_of()["sources"]
    check("contacts show their own latest week, not held back by results", t2["period"] == "Last 4 weeks, up to Jul 6, 2026", t2)
    check("engagement shows its own latest month", e2["period"] == "Last 12 months, Aug 2025 to Jul 2026", e2)
    check("results show the last week that has them", x2["period"] == "For contacts up to Jun 22, 2026", x2)
    check("the priority order shows the model's own cutoff", r2["period"] == "Based on results up to Jun 15, 2026", r2)

    # edge cases: one month, missing values, an unusual model version
    stub([{**PROD, "eng_from": "2025-03", "eng_to": "2025-03"}])
    check("a single month is not shown as a range", dd.as_of()["sources"][1]["period"] == "Last 12 months, Mar 2025", dd.as_of()["sources"][1])
    stub([{**PROD, "eng_from": "2025-11", "eng_to": "2026-02"}])
    check("a span across two years names both years", dd.as_of()["sources"][1]["period"] == "Last 12 months, Nov 2025 to Feb 2026", dd.as_of()["sources"][1])
    stub([{**PROD, "touches_to": "2026-13-45", "eng_from": "2025-00", "eng_to": "garbage"}])
    a = dd.as_of()
    check("a date that cannot be read is shown as stored, not crashed on or guessed", a["sources"][0]["period"] == "Last 4 weeks, up to 2026-13-45"
          and a["sources"][1]["period"] == "Last 12 months, 2025-00 to garbage", a)
    stub([{"touches_to": None, "outcomes_to": None, "eng_from": None, "eng_to": None, "mv": None}])
    a = dd.as_of()
    check("missing dates say so instead of printing None", all(s["period"].endswith("date unknown") for s in a["sources"]) and "None" not in a["line"], a)
    stub([{**PROD, "mv": "hand-built"}])
    check("a model version with no cutoff is shown as is", dd.as_of()["sources"][3]["period"] == "model hand-built", dd.as_of())
    stub([])
    check("an empty result does not crash", dd.as_of() == dd.UNAVAILABLE)
    stub([{"mv": "v2", "wk": "2026-06-29"}])
    check("a malformed row is treated as unavailable, not a crash", dd.as_of() == dd.UNAVAILABLE)
    stub(boom=True)
    check("a failed query never breaks the page: dates marked unavailable", dd.as_of() == dd.UNAVAILABLE and dd.UNAVAILABLE["sources"] == [])

    # the rep's list and the CSV carry it
    import fieldview as fv
    row = {"hcp_id": "H100001", "priority_rank": "1", "final_channel": "call", "segment": "Movers", "region": "Midwest", "why_short": "s",
           "why_now": "w", "message_guidance": "m", "evidence_pmid": "123", "evidence_title": "t", "done": "false", "scoring_week": "2026-06-29"}

    def fv_fake(sql):
        if "FROM ev JOIN" in sql:      # monthly progress: none done
            return []
        if "touches_to" in sql:
            return [PROD]
        if "ANY_VALUE(model_version) AS mv" in sql:
            return [{"mv": "v2", "wk": "2026-06-29"}]
        if "COUNT(*) AS n" in sql:
            return [{"n": "1"}]
        if "WITH ev AS" in sql and "priority_rank" in sql:
            return [row]
        return []
    fv.common.bq_query = fv_fake
    dd.common.bq_query = fv_fake
    fv._READY = True
    out = fv.week()
    check("the weekly list returns the dates with the rows", out["data_as_of"]["line"].startswith("Your recent contacts") and len(out["data_as_of"]["sources"]) == 4, out.get("data_as_of"))
    parsed = list(csv.reader(io.StringIO(fv.csv_text())))
    check("the CSV has a data-as-of column", parsed[0][-1] == "data as of (refresh = planned schedule)", parsed[0])
    check("every CSV row carries the line", parsed[1][-1] == dd.as_of()["line"], parsed[1])

    # the chat: added by code to answers built on data, not to refusals
    import agent2
    dd.common.bq_query = lambda sql: [PROD]

    def chat(tool_ok):
        def run_agent(system, user, tools, impls, max_steps=6, on_event=None):
            if tool_ok:
                on_event(0, "top_hcps", {"n": 1}, {"rows": [{"hcp_id": "H100001"}]}, "ok", "")
            return "H100001 is rank 1." if tool_ok else "I can only answer questions about the recommendations."
        agent2.common.run_agent = run_agent
        agent2.answer_check.review = lambda q, a, ev: {"answer": a, "review": {"blocked": False}}
        return agent2.ask("who first?")
    r = chat(True)
    check("an answer from the data gets the dates, from code", r.get("data_as_of") == dd.as_of()["line"] and "2026" not in r["answer"], r)
    r = chat(False)
    check("an off-topic refusal gets no dates", "data_as_of" not in r, r)
    agent2.answer_check.review = lambda q, a, ev: {"answer": "blocked text", "review": {"blocked": True}}
    agent2.common.run_agent = lambda s, u, t, i, max_steps=6, on_event=None: (on_event(0, "top_hcps", {}, {"rows": []}, "ok", ""), "x")[1]
    check("a blocked answer gets no dates (nothing is shown to date)", "data_as_of" not in agent2.ask("q"))

    # the page shows it: list header, each opened reason, and under chat answers
    page = open("console_page.html").read()
    check("the list shows the dates above the table", 'id="wkAsOf"' in page and "WK.asof=data.dates" in page)
    check("the list says how current the data is", "'How current is this data?'" in page)
    check("chat answers show the dates when given", "r.data_as_of" in page)
    check("the page says refresh rates are the planned schedule", "planned" in page and "refresh" in page)
    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
