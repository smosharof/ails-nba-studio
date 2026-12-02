"""recent_activity.py: the last 8 weeks and last 3 months of activity per HCP, for the list and the CSV. Offline (BigQuery
stubbed). Run:  python3 -I test_recent_activity.py"""
import sys
import threading
import time
sys.path.insert(0, ".")
import common
import recent_activity as ra
PASSES, FAILS = 0, []


def check(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


WEEKS = [{"hcp_id": "H100001", "week": "2026-05-18", "action": "email", "engaged": 1},
         {"hcp_id": "H100001", "week": "2026-05-25", "action": "call", "engaged": "1"},
         {"hcp_id": "H100001", "week": "2026-06-01", "action": "none", "engaged": 0},
         {"hcp_id": "H100001", "week": "2026-06-15", "action": "email", "engaged": 0},
         {"hcp_id": "H100002", "week": "2026-06-22", "action": "none", "engaged": 0}]
MONTHS = [{"hcp_id": "H100001", "month": "2026-06", "rep_calls": 4, "samples": 11, "emails_sent": 1, "emails_opened": 0, "web_visits": 4},
          {"hcp_id": "H100001", "month": "2026-05", "rep_calls": "0", "samples": 0, "emails_sent": 7, "emails_opened": 3, "web_visits": 7},
          {"hcp_id": "H100001", "month": "2026-04", "rep_calls": 1, "samples": 3, "emails_sent": 4, "emails_opened": 2, "web_visits": None}]


def main():
    sqls, threads, running, peak = [], set(), [0], [0]
    lock = threading.Lock()

    def fake(sql):
        with lock:
            sqls.append(sql); threads.add(threading.get_ident()); running[0] += 1; peak[0] = max(peak[0], running[0])
        time.sleep(0.3)
        with lock:
            running[0] -= 1
        return list(WEEKS) if "raw_touch_log" in sql else list(MONTHS)

    saved = common.bq_query
    common.bq_query = fake
    try:
        t0 = time.time()
        got = ra.fetch(["H100001", "H100002", "H100003", "H100001"])
        dt = time.time() - t0
    finally:
        common.bq_query = saved
    check("two queries, run at the same time", len(sqls) == 2 and peak[0] == 2 and dt < 0.55, (len(sqls), peak[0], round(dt, 2)))
    check("only the weekly log and the monthly panel are read, read-only", all(s.startswith("SELECT") for s in sqls) and any("raw_touch_log" in s for s in sqls) and any("raw_hcp_monthly" in s for s in sqls))
    check("each query asks for only the last 8 weeks and last 3 months, per HCP", any("<= 8" in s and "PARTITION BY hcp_id" in s for s in sqls) and any("<= 3" in s and "PARTITION BY hcp_id" in s for s in sqls))
    check("ids are listed once each", all(s.count("'H100001'") == 1 for s in sqls), sqls[0][:200])
    h1 = got["H100001"]
    check("weeks come back oldest first with a true/false response", [w["week"] for w in h1["weeks"]] == ["2026-05-18", "2026-05-25", "2026-06-01", "2026-06-15"]
          and [w["responded"] for w in h1["weeks"]] == [True, True, False, False], h1["weeks"])
    check("months come back newest first, as numbers", [m["month"] for m in h1["months"]] == ["2026-06", "2026-05", "2026-04"] and h1["months"][1]["rep_calls"] == 0, h1["months"])
    check("a missing value is 0, not a crash", h1["months"][2]["site_visits"] == 0, h1["months"][2])
    check("an HCP with rows in neither feed still gets an entry", got["H100003"] == {"weeks": [], "months": []}, got.get("H100003"))
    check("an HCP with only a no-contact week keeps it", got["H100002"]["weeks"] == [{"week": "2026-06-22", "action": "none", "responded": False}], got["H100002"])

    # ---- ids are validated before they reach SQL
    sqls2 = []
    common.bq_query = lambda sql: sqls2.append(sql) or []
    try:
        ok = ra.fetch(["H100001'; DROP TABLE x;--", "", None, "h100001", "H1", "H100001"])
        none_valid = ra.fetch(["bad", "'", None])
    finally:
        common.bq_query = saved
    check("a malformed id never reaches the SQL", all("DROP" not in s and "h100001" not in s for s in sqls2) and list(ok) == ["H100001"], (list(ok), sqls2[:1]))
    check("nothing valid means no query at all", none_valid == {} and len(sqls2) == 2, (none_valid, len(sqls2)))

    # ---- a failed read raises, so the caller can leave the cells blank
    def boom(sql):
        raise RuntimeError("bq down")
    common.bq_query = boom
    try:
        ra.fetch(["H100001"]); err = None
    except RuntimeError as e:
        err = str(e)
    finally:
        common.bq_query = saved
    check("a failed read is raised, not swallowed", err == "bq down", err)

    # ---- the CSV text
    check("dates read as people say them", ra.short_date("2026-06-01") == "Jun 1" and ra.short_date("2025-12-25") == "Dec 25" and ra.short_date("2026-13-01") == "2026-13-01" and ra.short_date(None) == "")
    check("the text lists only contacts, oldest first, with the response",
          ra.weeks_text(h1["weeks"]) == "May 18 email (responded); May 25 call (responded); Jun 15 email (no response)", ra.weeks_text(h1["weeks"]))
    check("weeks with no contact say so", ra.weeks_text(got["H100002"]["weeks"]) == "no contact in the last 8 weeks")
    check("no rows at all says no activity on record", ra.weeks_text([]) == "no activity on record")
    check("the months add up", ra.month_totals(h1["months"]) == {"rep_calls": 5, "samples": 14, "emails_sent": 12, "emails_opened": 5, "site_visits": 11}, ra.month_totals(h1["months"]))
    check("no monthly data is blank, never zero", ra.month_totals([]) == {k: "" for k in ("rep_calls", "samples", "emails_sent", "emails_opened", "site_visits")})
    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
