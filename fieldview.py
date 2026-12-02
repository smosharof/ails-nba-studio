#!/usr/bin/env python3
"""The field rep's view of the recommendations: this week's contact list, progress toward a monthly outreach target, and
a way to mark a contact as done.

SIMULATED: the data has no reps and no targets. Each region stands in for one rep (Rep 1 to Rep 5) and every rep has the
same monthly target (REP_MONTHLY_TARGET). In production both would come from the CRM. The page says so.

"Done" marks are an append-only event log (nba.rep_activity): ticking or unticking adds a row, and the latest row per HCP
and scoring week wins. That avoids UPDATE/DELETE statements, which BigQuery rations per table. The table holds the
signed-in person's address, so it is hidden from the console's data browser.
"""
import csv
import io
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import common
import data_dates
import recent_activity

REC = "nba.recommendations_final"
ACT = "nba.rep_activity"
HCP_RE = re.compile(r"H\d{4,8}$")
CHANNELS = ("call", "email", "digital")
REGIONS = ("Midwest", "Northeast", "South", "Southeast", "West")                 # one simulated rep per region
REPS = {f"Rep {i} ({r})": r for i, r in enumerate(REGIONS, 1)}
REP_MONTHLY_TARGET = 100                                                           # simulated: calls per rep per month
# Who carries each channel out. Only calls are the rep's own task, so only calls can be marked done by a rep; email goes
# out through Marketing Cloud and digital through the agency, and are shown so the rep knows what each HCP is receiving.
CARRIED_OUT_BY = {"call": "Rep", "email": "Marketing Cloud", "digital": "Agency"}
PAGE_DEFAULT, PAGE_MAX = 25, 100
CSV_MAX = 5000

_READY = False
_LOCK = threading.Lock()


def ensure_table():
    """Create the event table once per process (BigQuery rations table updates, so not on every request)."""
    global _READY
    if _READY:
        return
    with _LOCK:
        if _READY:
            return
        common.bq_query(f"CREATE TABLE IF NOT EXISTS {ACT} (hcp_id STRING, scoring_week STRING, done BOOL, done_at TIMESTAMP, by_user STRING)")
        _READY = True


def _where(rep, channel):
    """WHERE clause for a rep and channel filter. Both are checked against fixed lists, so no user text reaches the SQL."""
    where = ["r.contact_flag"]
    if rep and rep != "all":
        if rep not in REPS:
            raise ValueError("unknown rep")
        where.append(f"m.region = '{REPS[rep]}'")
    if channel and channel != "all":
        if channel not in CHANNELS:
            raise ValueError("channel must be call, email or digital")
        where.append(f"r.final_channel = '{channel}'")
    return " AND ".join(where)


def _rep_of(region):
    return next((k for k, v in REPS.items() if v == region), str(region))


_ROWS_SQL = """
WITH ev AS (SELECT hcp_id, scoring_week, done, ROW_NUMBER() OVER (PARTITION BY hcp_id, scoring_week ORDER BY done_at DESC) AS rn FROM {act})
SELECT r.hcp_id, r.priority_rank, r.final_channel, r.segment, m.region, r.why_short, r.why_now, r.message_guidance,
       CAST(r.evidence_pmid AS STRING) AS evidence_pmid, r.evidence_title, COALESCE(e.done, FALSE) AS done,
       CAST(r.scoring_week AS STRING) AS scoring_week
FROM {rec} r JOIN nba.raw_hcp_master m USING (hcp_id)
LEFT JOIN (SELECT * FROM ev WHERE rn = 1) e ON e.hcp_id = r.hcp_id AND e.scoring_week = CAST(r.scoring_week AS STRING)
WHERE {where} ORDER BY r.priority_rank {limit}
"""


def _shape(r, act=None):
    """One contact as the page and the CSV use it. `act` is recent_activity.fetch's result, or None if it could not be read."""
    return {"hcp_id": r["hcp_id"], "rank": int(r["priority_rank"]), "channel": r["final_channel"], "segment": r["segment"],
            "by": CARRIED_OUT_BY.get(r["final_channel"], ""), "region": r["region"], "rep": _rep_of(r["region"]), "short": r["why_short"] or "", "why": r["why_now"] or "",
            "message": r["message_guidance"] or "", "pmid": r["evidence_pmid"] or "", "study": r["evidence_title"] or "",
            "done": bool(r["done"] in (True, "true", "True")),
            "activity": None if act is None else act.get(r["hcp_id"], {"weeks": [], "months": []})}


def _activity(hcp_ids):
    """Recent activity for these HCPs, or None if it cannot be read: the list and the CSV still work without it."""
    try:
        return recent_activity.fetch(hcp_ids)
    except Exception as e:  # noqa: BLE001
        print(f"recent activity unavailable: {e!r}", file=sys.stderr)
        return None


def progress(rep=None):
    """Calls marked done this calendar month against the (simulated) target, for one rep or for everyone."""
    ensure_table()
    rows = common.bq_query(
        f"WITH ev AS (SELECT hcp_id, scoring_week, done, done_at, ROW_NUMBER() OVER (PARTITION BY hcp_id, scoring_week ORDER BY done_at DESC) AS rn FROM {ACT}) "
        "SELECT m.region, COUNT(*) AS n FROM ev JOIN nba.raw_hcp_master m USING (hcp_id) "
        "WHERE ev.rn = 1 AND ev.done AND ev.done_at >= TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), MONTH) GROUP BY 1")
    by_region = {r["region"]: int(r["n"]) for r in rows}
    if rep and rep != "all":
        if rep not in REPS:
            raise ValueError("unknown rep")
        return {"done": by_region.get(REPS[rep], 0), "target": REP_MONTHLY_TARGET}
    return {"done": sum(by_region.values()), "target": REP_MONTHLY_TARGET * len(REPS)}


def week(rep=None, channel=None, offset=0, limit=PAGE_DEFAULT):
    """One page of this week's contacts, in priority order, plus the total for the filter and the monthly progress."""
    ensure_table()
    offset, limit = max(0, int(offset or 0)), max(1, min(int(limit or PAGE_DEFAULT), PAGE_MAX))
    where = _where(rep, channel)
    with ThreadPoolExecutor(max_workers=5) as pool:       # the reads do not depend on each other and each costs about a second
        rows_f = pool.submit(common.bq_query, _ROWS_SQL.format(act=ACT, rec=REC, where=where, limit=f"LIMIT {limit} OFFSET {offset}"))
        total_f = pool.submit(common.bq_query, f"SELECT COUNT(*) AS n FROM {REC} r JOIN nba.raw_hcp_master m USING (hcp_id) WHERE {where}")
        meta_f = pool.submit(common.bq_query, f"SELECT ANY_VALUE(model_version) AS mv, CAST(MAX(scoring_week) AS STRING) AS wk FROM {REC}")
        progress_f = pool.submit(progress, rep)
        dates_f = pool.submit(data_dates.as_of)
        rows = rows_f.result()
        act = _activity([r["hcp_id"] for r in rows])      # needs the rows; the other reads are still running meanwhile
        total, meta = int(total_f.result()[0]["n"]), meta_f.result()[0]
        return {"rows": [_shape(r, act) for r in rows], "total": total, "offset": offset, "limit": limit,
                "progress": progress_f.result(), "reps": list(REPS), "scoring_week": meta["wk"], "model_version": meta["mv"],
                "data_as_of": dates_f.result()}


def _cell(v):
    """A CSV cell that a spreadsheet will not run as a formula."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def csv_filename(channel=None):
    """Download name; the channel is checked against the fixed list, so nothing a person typed reaches a header."""
    return f"contacts_{channel if channel in CHANNELS else 'all'}_this_week.csv"


def csv_text(rep=None, channel=None):
    """The same list, every row, as CSV for Excel or Sheets. For email and digital it doubles as the handoff file."""
    ensure_table()
    rows = common.bq_query(_ROWS_SQL.format(act=ACT, rec=REC, where=_where(rep, channel), limit=f"LIMIT {CSV_MAX}"))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["rank", "hcp_id", "channel", "carried out by", "segment", "region", "rep (simulated)", "why", "approved_message", "done (calls only)",
                "recent_activity (last 8 wks)", "rep_calls (last 3 mo)", "samples (last 3 mo)", "emails_sent (last 3 mo)",
                "emails_opened (last 3 mo)", "site_visits (last 3 mo)", "data as of (refresh = planned schedule)"])
    as_of = data_dates.as_of()["line"]       # the file travels without the page, so each row carries its dates
    act = _activity([r["hcp_id"] for r in rows])
    for r in (_shape(x, act) for x in rows):
        a = r["activity"]                    # None when it could not be read: those cells are left blank, not guessed
        tot = recent_activity.month_totals(a["months"] if a else [])
        w.writerow([_cell(x) for x in (r["rank"], r["hcp_id"], r["channel"], r["by"], r["segment"], r["region"], r["rep"], r["why"],
                                       r["message"], "yes" if r["done"] else "",
                                       recent_activity.weeks_text(a["weeks"]) if a else "",
                                       tot["rep_calls"], tot["samples"], tot["emails_sent"], tot["emails_opened"], tot["site_visits"], as_of)])
    return buf.getvalue()


def mark_done(hcp_id, done, user):
    """Record that a call was done (or un-done). Only HCPs on the current contact list can be marked, and only for calls."""
    ensure_table()
    if not HCP_RE.match(str(hcp_id or "")):
        raise ValueError("hcp_id must look like H100123")
    row = common.bq_query(f"SELECT CAST(scoring_week AS STRING) AS wk, final_channel FROM {REC} WHERE hcp_id = '{hcp_id}' AND contact_flag")
    if not row:
        raise ValueError(f"{hcp_id} is not on this week's contact list")
    if row[0]["final_channel"] != "call":
        ch = row[0]["final_channel"]
        raise ValueError(f"{hcp_id} is {'an' if ch == 'email' else 'a'} {ch} contact, carried out by {CARRIED_OUT_BY.get(ch, 'someone else')}, so reps do not mark it done")
    who = str(user or "")[:200].replace("\\", "\\\\").replace("'", "\\'")
    flag = "TRUE" if bool(done) else "FALSE"
    common.bq_query(f"INSERT INTO {ACT} (hcp_id, scoring_week, done, done_at, by_user) VALUES ('{hcp_id}', '{row[0]['wk']}', {flag}, CURRENT_TIMESTAMP(), '{who}')")
    return {"hcp_id": hcp_id, "done": bool(done), "scoring_week": row[0]["wk"]}
