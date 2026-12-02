"""Recent activity for an HCP, for the field rep's list and its CSV.

Two real sources, shown separately and labelled, because they are separate feeds that do not always agree:
  - the weekly log (nba.raw_touch_log): what was done each week and whether the HCP responded, last 8 weeks
  - the monthly panel (nba.raw_hcp_monthly): rep calls, samples left, emails sent and opened, site visits, last 3 months

We hold no call notes, email text or visit dates, so none are ever shown; this is activity, not notes.

  fetch(hcp_ids)    ->  {hcp_id: {"weeks": [...], "months": [...]}}   (two queries, run together)
  weeks_text(weeks) ->  "May 18 email (responded); Jun 15 email (no response)"      (for the CSV)
  month_totals(m)   ->  the last months added up                                      (for the CSV)
"""
import calendar
import re
from concurrent.futures import ThreadPoolExecutor

import common

HCP_RE = re.compile(r"H\d{4,8}$")
WEEKS, MONTHS = 8, 3

_WEEKS_SQL = ("SELECT hcp_id, CAST(week AS STRING) AS week, action, engaged FROM nba.raw_touch_log WHERE hcp_id IN ({ids}) "
              f"QUALIFY ROW_NUMBER() OVER (PARTITION BY hcp_id ORDER BY week DESC) <= {WEEKS} ORDER BY hcp_id, week")
_MONTHS_SQL = ("SELECT hcp_id, CAST(month AS STRING) AS month, rep_calls, samples, emails_sent, emails_opened, web_visits "
               "FROM nba.raw_hcp_monthly WHERE hcp_id IN ({ids}) "
               f"QUALIFY ROW_NUMBER() OVER (PARTITION BY hcp_id ORDER BY month DESC) <= {MONTHS} ORDER BY hcp_id, month DESC")


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def fetch(hcp_ids):
    """Recent activity for these HCPs. Every id is checked first, so only well-formed ids ever reach the SQL."""
    ids = sorted({h for h in hcp_ids if HCP_RE.match(str(h or ""))})
    if not ids:
        return {}
    listed = ", ".join(f"'{h}'" for h in ids)
    with ThreadPoolExecutor(max_workers=2) as pool:
        w = pool.submit(common.bq_query, _WEEKS_SQL.format(ids=listed))
        m = pool.submit(common.bq_query, _MONTHS_SQL.format(ids=listed))
        week_rows, month_rows = w.result(), m.result()
    out = {h: {"weeks": [], "months": []} for h in ids}
    for r in week_rows:                                   # oldest to newest
        out[r["hcp_id"]]["weeks"].append({"week": r["week"], "action": r["action"], "responded": _int(r["engaged"]) == 1})
    for r in month_rows:                                  # newest first
        out[r["hcp_id"]]["months"].append({"month": r["month"], "rep_calls": _int(r["rep_calls"]), "samples": _int(r["samples"]),
                                           "emails_sent": _int(r["emails_sent"]), "emails_opened": _int(r["emails_opened"]),
                                           "site_visits": _int(r["web_visits"])})
    return out


def short_date(day):
    """'2026-06-01' -> 'Jun 1'. Anything unreadable is shown as stored."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(day or ""))
    if not m or not 1 <= int(m.group(2)) <= 12:
        return str(day or "")
    return f"{calendar.month_abbr[int(m.group(2))]} {int(m.group(3))}"


def weeks_text(weeks):
    """Only the weeks with a contact, oldest first. Says so when there is no activity on record, or no contact."""
    if not weeks:
        return "no activity on record"
    parts = [f'{short_date(w["week"])} {w["action"]} ({"responded" if w["responded"] else "no response"})' for w in weeks if w["action"] != "none"]
    return "; ".join(parts) or f"no contact in the last {WEEKS} weeks"


def month_totals(months):
    """The recent months added up; empty strings (not zeros) when there is no monthly data, so a blank never reads as 'none'."""
    keys = ("rep_calls", "samples", "emails_sent", "emails_opened", "site_visits")
    if not months:
        return {k: "" for k in keys}
    return {k: sum(m[k] for m in months) for k in keys}
