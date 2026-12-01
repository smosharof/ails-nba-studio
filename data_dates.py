"""When the data behind each recommendation was collected, and how often each source refreshes.

A reason mixes data of different ages: the last 4 weeks of calls, emails and digital touches; email opens and site
visits averaged over 2025; and a ranking from a model trained on prescribing outcomes up to its cutoff. This module
reads those dates from the tables (nothing is typed in) and pairs each with how often the source refreshes, so the
rep's list, the CSV and the chat all show the same line from one place.

The refresh rates are the planned real-world schedule: our simulated data was loaded once. The page says so.

  as_of()  ->  {"sources": [{"source", "period", "refresh"}, ...], "line": "Source: period, refresh · ..."}

Standard library only, so it runs inside the chat service unchanged.
"""
import re
import sys

import common

RETRAIN_AFTER_WEEKS = 2      # must equal workflow.MIN_NEW_WEEKS (Gate 1); test_data_dates.py checks
ENGAGEMENT_BEFORE = "2026"   # Layer 2 averages engagement over months before this; test_data_dates.py checks

_SQL = f"""SELECT
  (SELECT CAST(MAX(week) AS STRING) FROM nba.uplift_train) AS touches_to,
  (SELECT MIN(CAST(month AS STRING)) FROM nba.raw_hcp_monthly WHERE CAST(month AS STRING) < '{ENGAGEMENT_BEFORE}') AS eng_from,
  (SELECT MAX(CAST(month AS STRING)) FROM nba.raw_hcp_monthly WHERE CAST(month AS STRING) < '{ENGAGEMENT_BEFORE}') AS eng_to,
  (SELECT ANY_VALUE(model_version) FROM nba.recommendations_final) AS mv"""

UNAVAILABLE = {"sources": [], "line": "Data dates are unavailable right now."}


def _span(first, last):
    if not first or not last:
        return "date unknown"
    return first if first == last else f"{first} to {last}"


def _model(mv):
    if not mv:
        return "model date unknown"
    m = re.search(r"thru-(\d{4}-\d{2}-\d{2})", mv)
    return f"model trained on outcomes through {m.group(1)}" if m else f"model {mv}"


def as_of():
    """Each source's period and refresh rate. If the dates cannot be read, says so rather than breaking the page."""
    try:
        r = common.bq_query(_SQL)[0]
        sources = [
            {"source": "Recent calls, emails and digital touches",
             "period": f"4 weeks to {r['touches_to']}" if r["touches_to"] else "date unknown", "refresh": "updates weekly"},
            {"source": "Email opens and site visits", "period": _span(r["eng_from"], r["eng_to"]), "refresh": "updates monthly"},
            {"source": "Ranking", "period": _model(r["mv"]), "refresh": f"retrained when {RETRAIN_AFTER_WEEKS} new weeks of outcomes arrive"},
        ]
    except Exception as e:     # query failed, came back empty or malformed: say so rather than break the list or the chat
        print(f"data_dates: dates unavailable: {e!r}", file=sys.stderr)
        return UNAVAILABLE
    return {"sources": sources, "line": " · ".join(f"{s['source']}: {s['period']}, {s['refresh']}" for s in sources)}
