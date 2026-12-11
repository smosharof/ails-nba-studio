"""fieldview.py: the field rep's list, CSV and done marks. Offline (BigQuery is stubbed). Run:  python3 -I test_fieldview.py"""
import csv
import io
import sys
sys.path.insert(0, ".")
import fieldview as fv
PASSES, FAILS = 0, []


def check(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValueError:
        return True
    return False


def main():
    sqls, answers = [], []

    def fake(sql):
        sqls.append(sql)
        for key, rows in answers:
            if key in sql:
                if isinstance(rows, Exception):
                    raise rows
                return rows
        return []
    fv.common.bq_query = fake
    fv._READY = False

    check("five simulated reps, one per region", len(fv.REPS) == 5 and set(fv.REPS.values()) == set(fv.REGIONS) and "Rep 1 (Midwest)" in fv.REPS)
    w = fv._where("Rep 2 (Northeast)", "call")
    check("rep and channel become fixed filters", "m.region = 'Northeast'" in w and "r.final_channel = 'call'" in w and "r.contact_flag" in w, w)
    check("no filter means every contact", fv._where(None, None) == "r.contact_flag" and fv._where("all", "all") == "r.contact_flag")
    check("an unknown rep is refused", raises(fv._where, "Rep 1'; DROP TABLE x;--", None))
    check("an unknown channel is refused", raises(fv._where, None, "fax") and raises(fv._where, None, "call' OR '1'='1"))

    check("a calendar date is strict ISO", fv.calendar_day("2028-02-29") == "2028-02-29"
          and raises(fv.calendar_day, "2026-02-29") and raises(fv.calendar_day, "20261210"))
    check("briefing explains the actual recorded limit", fv.briefing({"substituted_from":"email",
          "blocked_reason":"email blocked: no email consent"}) == "No email consent on file.")
    check("briefing handles single and double digit recency", all(str(n) in fv.briefing(
          {"why_short": f"Movers; {n} wk since last call; opens 43% of emails"}) for n in (1, 11)))
    check("planning rejects invalid records before writing", raises(fv.plan_call, "bad", "2026-06-29", None)
          and raises(fv.plan_call, "H100001", "bad", None) and raises(fv.plan_call, "H100001", "2026-06-29", "bad"))
    fv.plan_call("H100001", "2026-06-29", "2026-12-11")
    check("plan eligibility and insert share a transaction", all(v in sqls[-1] for v in
          ("BEGIN TRANSACTION", "ASSERT EXISTS", "contact_flag", "final_channel='call'", "COMMIT TRANSACTION")))
    fv.plan_call("H100001", "2026-06-29", None)
    check("removing a plan appends a null date", "NULL" in sqls[-1] and "INSERT INTO" in sqls[-1])
    sqls.clear()
    dashboard = fv.call_plan("Rep 2 (Northeast)")
    check("opening the dashboard is read only", all(s.lstrip().upper().startswith(("WITH","SELECT")) for s in sqls))
    check("empty territory keeps its own target and totals", dashboard["rows"] == [] and dashboard["target"] == 100)
    check("calendar keeps old scores and uses logged dates for legacy marks", any(
          "FULL JOIN calendar" in s and "COALESCE(call_date,DATE(done_at," in s and "m.region='Northeast'" in s for s in sqls))

    # ensure_table creates once
    del sqls[:]
    fv.ensure_table(); fv.ensure_table(); fv.ensure_table()
    check("the event table is created once per process", len(sqls) == 1 and "CREATE TABLE IF NOT EXISTS nba.rep_activity" in sqls[0], sqls)

    # week(): paging is clamped, results shaped, progress and totals included
    row = {"hcp_id": "H100001", "priority_rank": "1", "final_channel": "call", "segment": "Movers", "region": "Midwest", "why_short": "s",
           "why_now": "w", "message_guidance": "m", "evidence_pmid": "123", "evidence_title": "t", "done": "true", "scoring_week": "2026-06-29"}
    answers[:] = [("COUNT(*) AS n FROM nba.recommendations_final", [{"n": "1800"}]), ("ANY_VALUE(model_version)", [{"mv": "v2", "wk": "2026-06-29"}]),
                  ("FROM ev JOIN", [{"region": "Midwest", "n": "7"}, {"region": "West", "n": "3"}]), ("WITH ev AS", [row]),
                  ("FROM nba.raw_touch_log", [{"hcp_id": "H100001", "week": "2026-06-01", "action": "call", "engaged": 1}, {"hcp_id": "H100001", "week": "2026-06-15", "action": "email", "engaged": 0}]),
                  ("FROM nba.raw_hcp_monthly", [{"hcp_id": "H100001", "month": "2026-06", "rep_calls": 4, "samples": 11, "emails_sent": 1, "emails_opened": 0, "web_visits": 4},
                                                {"hcp_id": "H100001", "month": "2026-05", "rep_calls": 0, "samples": 0, "emails_sent": 7, "emails_opened": 3, "web_visits": 7}])]
    del sqls[:]
    out = fv.week("Rep 1 (Midwest)", "call", offset=-5, limit=100000)
    rows_sql = next(s for s in sqls if "ORDER BY r.priority_rank" in s)
    check("the page size is capped and a negative offset is zero", "LIMIT 100 OFFSET 0" in rows_sql, rows_sql[-60:])
    check("rows are shaped for the page", out["rows"][0] == {"hcp_id": "H100001", "rank": 1, "channel": "call", "segment": "Movers", "region": "Midwest",
          "by": "Rep", "rep": "Rep 1 (Midwest)", "short": "s", "why": "w", "message": "m", "pmid": "123", "study": "t", "done": True,
          "activity": {"weeks": [{"week": "2026-06-01", "action": "call", "responded": True}, {"week": "2026-06-15", "action": "email", "responded": False}],
                       "months": [{"month": "2026-06", "rep_calls": 4, "samples": 11, "emails_sent": 1, "emails_opened": 0, "site_visits": 4},
                                  {"month": "2026-05", "rep_calls": 0, "samples": 0, "emails_sent": 7, "emails_opened": 3, "site_visits": 7}]}}, out["rows"][0])
    check("recent activity is read once for the whole page, not once per row", sum(1 for s in sqls if "raw_touch_log" in s and "hcp_id IN" in s) == 1 and sum(1 for s in sqls if "raw_hcp_monthly" in s and "hcp_id IN" in s) == 1)
    answers.append(("FROM nba.raw_touch_log", RuntimeError("bq down")))
    answers.insert(0, ("FROM nba.raw_touch_log", RuntimeError("bq down")))
    out2 = fv.week("Rep 1 (Midwest)", "call", 0, 25)
    check("if recent activity cannot be read the list still loads, with the activity marked unavailable", len(out2["rows"]) == 1 and out2["rows"][0]["activity"] is None and out2["total"] == 1800, out2["rows"][0].get("activity"))
    del answers[0], answers[-1]
    check("total, week and model come back", out["total"] == 1800 and out["scoring_week"] == "2026-06-29" and out["model_version"] == "v2")
    check("one rep's progress counts only their region", out["progress"] == {"done": 7, "target": fv.REP_MONTHLY_TARGET}, out["progress"])
    all_p = fv.progress(None)
    check("everyone's progress adds up against five targets", all_p == {"done": 10, "target": fv.REP_MONTHLY_TARGET * 5}, all_p)
    check("progress counts this month's latest 'done' events", any("TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), MONTH)" in s and "ev.done" in s for s in sqls))

    # CSV: header, a row, and spreadsheet-formula protection
    evil = {**row, "why_now": "=HYPERLINK(\"http://x\")", "message_guidance": "+cmd", "done": "false"}
    activity_answers = [a for a in answers if a[0] in ("FROM nba.raw_touch_log", "FROM nba.raw_hcp_monthly") and not isinstance(a[1], Exception)]
    answers[:] = [("WITH ev AS", [evil])] + activity_answers
    text = fv.csv_text(None, None)
    parsed = list(csv.reader(io.StringIO(text)))
    check("CSV has the header and one row", parsed[0][:4] == ["rank", "hcp_id", "channel", "carried out by"] and parsed[0][9] == "done (calls only)" and len(parsed) == 2, parsed)
    check("CSV says who carries each channel out", parsed[1][3] == "Rep", parsed[1])
    check("CSV has the six recent-activity columns before the dates column", parsed[0][10:16] == ["recent_activity (last 8 wks)", "rep_calls (last 3 mo)", "samples (last 3 mo)",
          "emails_sent (last 3 mo)", "emails_opened (last 3 mo)", "site_visits (last 3 mo)"] and parsed[0][-1].startswith("data as of") and len(parsed[0]) == 17, parsed[0])
    check("CSV lists recent contacts as text and adds the months up", parsed[1][10] == "Jun 1 call (responded); Jun 15 email (no response)" and parsed[1][11:16] == ["4", "11", "8", "3", "11"], parsed[1][10:16])
    answers.insert(0, ("FROM nba.raw_touch_log", RuntimeError("bq down")))
    blank = list(csv.reader(io.StringIO(fv.csv_text(None, None))))
    del answers[0]
    check("if recent activity cannot be read the CSV still downloads, with those cells blank", len(blank) == 2 and blank[1][10:16] == [""] * 6 and blank[1][-1] != "", blank[1][10:])
    check("CSV cells that start like a formula are neutralised", parsed[1][7].startswith("'=") and parsed[1][8].startswith("'+"), parsed[1])
    answers[:] = [("WITH ev AS", [row])]
    done_row = list(csv.reader(io.StringIO(fv.csv_text(None, None))))[1]
    check("CSV marks done rows only", parsed[1][9] == "" and done_row[9] == "yes", (parsed[1][9], done_row[9]))
    check("the export is named by channel, and a hostile channel cannot reach the name",
          fv.csv_filename("email") == "contacts_email_this_week.csv" and fv.csv_filename(None) == "contacts_all_this_week.csv"
          and fv.csv_filename('x"; evil') == "contacts_all_this_week.csv")
    check("who carries each channel out", fv.CARRIED_OUT_BY == {"call": "Rep", "email": "Marketing Cloud", "digital": "Agency"})
    em = {**row, "final_channel": "email"}
    check("an email row says Marketing Cloud, not a rep", fv._shape(em)["by"] == "Marketing Cloud" and fv._shape({**row, "final_channel": "digital"})["by"] == "Agency")

    # mark_done
    del sqls[:]
    check("a bad id is refused", raises(fv.mark_done, "H1; DROP", True, "a@b.edu") and raises(fv.mark_done, "", True, "a@b.edu"))
    answers[:] = []
    check("an HCP not on the list cannot be marked", raises(fv.mark_done, "H100001", True, "a@b.edu"))
    check("nothing was written for a refused mark", not any("INSERT INTO" in s for s in sqls))
    del sqls[:]
    for chan, who in (("email", "Marketing Cloud"), ("digital", "Agency")):
        answers[:] = [("contact_flag", [{"wk": "2026-06-29", "final_channel": chan}])]
        try:
            fv.mark_done("H100001", True, "a@b.edu"); msg = ""
        except ValueError as e:
            msg = str(e)
        check(f"a {chan} contact cannot be marked done, and the reason names {who}", who in msg and "do not mark it done" in msg, msg)
        check(f"the {chan} refusal reads correctly", ("is an email contact" if chan == "email" else "is a digital contact") in msg, msg)
    check("nothing was written for a non-call", not any("INSERT INTO" in s for s in sqls))
    answers[:] = [("contact_flag", [{"wk": "2026-06-29", "final_channel": "call"}])]
    del sqls[:]
    r = fv.mark_done("H100001", True, "rep'one@example.edu")
    ins = next(s for s in sqls if "INSERT INTO nba.rep_activity" in s)
    check("a mark appends one event with the week and person", "'H100001', '2026-06-29', TRUE" in ins and r == {"hcp_id": "H100001", "done": True, "scoring_week": "2026-06-29"}, ins)
    check("the person's address is escaped", "rep\\'one@example.edu" in ins, ins)
    del sqls[:]
    fv.mark_done("H100001", False, "a@b.edu")
    check("un-marking adds a FALSE event, it never deletes", any("'2026-06-29', FALSE" in s for s in sqls) and not any("DELETE" in s or "UPDATE" in s for s in sqls))
    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
