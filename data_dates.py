"""When the data behind each recommendation was collected, and how often each source refreshes.

Each kind of data runs on its own clock, so the fast ones are never held back by the slow one:
  - outreach (calls, emails, digital touches): the latest week of contacts, whether or not its results are in
  - digital engagement (email opens, site visits): the last 12 months up to the latest month that has them
  - prescribing outcomes: the latest week whose prescription results have arrived (they trail the contacts)
  - the priority order: the model's training cutoff, which moves only when enough results arrive (Gate 1)
This module reads those dates from the tables (nothing is typed in) and pairs each with how often the source
refreshes, so the rep's list, the CSV and the chat all show the same line from one place. It also owns the engagement
window, so Layer 2's reasons and the dates shown here cannot drift apart.

The refresh rates are the planned real-world schedule: our simulated data was loaded once. The page says so.

  as_of()  ->  {"sources": [{"source", "period", "refresh"}, ...], "line": "Source: period (refresh) · ..."}

Wording is for field reps: dates as people say them ("Jun 29, 2026", "Jan to Dec 2025"), no model jargon.

Standard library only, so it runs inside the chat service unchanged.
"""
import re
import sys

import common

RETRAIN_AFTER_WEEKS = 2      # must equal workflow.MIN_NEW_WEEKS (Gate 1); test_data_dates.py checks
ENGAGEMENT_MONTHS = 12       # how far back the reasons look for email opens and site visits

# Engagement follows its own latest month, not the prescription date or a fixed year. month is stored as 'YYYY-MM'.
# Only the reasons use this window; the model's features keep their own guard (02_build_features.sql).
_ENG_HAS = "(emails_sent IS NOT NULL OR web_visits IS NOT NULL)"
_ENG_LATEST = f"(SELECT MAX(month) FROM nba.raw_hcp_monthly WHERE {_ENG_HAS})"
ENGAGEMENT_WINDOW = (f"{_ENG_HAS} AND month <= {_ENG_LATEST} AND month > FORMAT_DATE('%Y-%m', "
                     f"DATE_SUB(PARSE_DATE('%Y-%m', {_ENG_LATEST}), INTERVAL {ENGAGEMENT_MONTHS} MONTH))")

_SQL = f"""SELECT
  (SELECT CAST(MAX(week) AS STRING) FROM nba.uplift_train) AS touches_to,
  (SELECT CAST(MAX(week) AS STRING) FROM nba.raw_touch_log WHERE nbrx_2w IS NOT NULL) AS outcomes_to,
  (SELECT MIN(month) FROM nba.raw_hcp_monthly WHERE {ENGAGEMENT_WINDOW}) AS eng_from,
  (SELECT MAX(month) FROM nba.raw_hcp_monthly WHERE {ENGAGEMENT_WINDOW}) AS eng_to,
  (SELECT ANY_VALUE(model_version) FROM nba.recommendations_final) AS mv"""

UNAVAILABLE = {"sources": [], "line": "Data dates are unavailable right now."}


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _ym(value):
    """'2025-03' or '2025-03-..' -> (2025, 'Mar'); None if it is not a real year and month."""
    m = re.match(r"(\d{4})-(\d{2})", value or "")
    return (int(m.group(1)), MONTHS[int(m.group(2)) - 1]) if m and 1 <= int(m.group(2)) <= 12 else None


def _day(value):
    """'2026-06-29' -> 'Jun 29, 2026'. Anything unreadable is shown as stored rather than guessed."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value)
    if not m or not 1 <= int(m.group(2)) <= 12 or not 1 <= int(m.group(3)) <= 31:
        return value
    return f"{MONTHS[int(m.group(2)) - 1]} {int(m.group(3))}, {m.group(1)}"


def _span(first, last):
    """Months as people say them: 'Mar 2025', 'Jan to Dec 2025', 'Nov 2025 to Feb 2026'."""
    if not first or not last:
        return "date unknown"
    a, b = _ym(first), _ym(last)
    if not a or not b:
        return first if first == last else f"{first} to {last}"
    if a == b:
        return f"{a[1]} {a[0]}"
    return f"{a[1]} to {b[1]} {a[0]}" if a[0] == b[0] else f"{a[1]} {a[0]} to {b[1]} {b[0]}"


def _model(mv):
    if not mv:
        return "date unknown"
    m = re.search(r"thru-(\d{4}-\d{2}-\d{2})", mv)
    return f"Based on results up to {_day(m.group(1))}" if m else f"model {mv}"


def as_of():
    """Each source's period and refresh rate. If the dates cannot be read, says so rather than breaking the page."""
    try:
        r = common.bq_query(_SQL)[0]
        sources = [
            {"source": "Your recent contacts (calls, emails, digital)",
             "period": f"Last 4 weeks, up to {_day(r['touches_to'])}" if r["touches_to"] else "date unknown", "refresh": "Updated weekly"},
            {"source": "Email opens and website visits",
             "period": f"Last {ENGAGEMENT_MONTHS} months, {_span(r['eng_from'], r['eng_to'])}" if r["eng_from"] and r["eng_to"] else "date unknown",
             "refresh": "Updated monthly"},
            {"source": "Prescription results",
             "period": f"For contacts up to {_day(r['outcomes_to'])}" if r["outcomes_to"] else "date unknown",
             "refresh": "Updated weekly, arrive after contacts"},
            {"source": "Priority order", "period": _model(r["mv"]),
             "refresh": f"Refreshed when {RETRAIN_AFTER_WEEKS} new weeks of results arrive"},
        ]
    except Exception as e:     # query failed, came back empty or malformed: say so rather than break the list or the chat
        print(f"data_dates: dates unavailable: {e!r}", file=sys.stderr)
        return UNAVAILABLE
    return {"sources": sources, "line": " · ".join(f"{s['source']}: {s['period']} ({s['refresh'].lower()})" for s in sources)}
