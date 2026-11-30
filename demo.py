#!/usr/bin/env python3
"""Demo data controls. Small, labelled, fully reversible changes to the SOURCE data so each part of
the workflow can be shown on demand:

  I   Consent withdrawal   set ONE HCP's email consent to 0
                           -> Layer 2 blocks email for that HCP
  II  Rewind the model     retrain Layer 1 only through an earlier week, as if the latest outcomes had
                           not arrived yet -> Gate 1 will say RETRAIN

Every change is recorded in nba.demo_changes (with the original value), and reset() restores the
production state exactly: consent restored, the production model re-trained if it was rewound, and
Layer 2 republished.
None of this touches the original course files.
"""
from __future__ import annotations

import json
import re
import sys
import threading
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import layer2  # noqa: E402
import workflow  # noqa: E402

HCP_RE = re.compile(r"H\d{4,8}$")


_TABLES_READY = False
_TABLES_LOCK = threading.Lock()


def ensure_tables():
    """Create the bookkeeping table once per process.

    BigQuery counts every CREATE TABLE (even IF NOT EXISTS) as a table update and allows only about 5 per 10 seconds per
    table, so running this on every page refresh made the status card fail with 'exceeded quota for table update
    operations'. Nothing here ever drops that table, so checking once is enough."""
    global _TABLES_READY
    if _TABLES_READY:
        return
    with _TABLES_LOCK:
        if _TABLES_READY:
            return
        common.bq_query("CREATE TABLE IF NOT EXISTS nba.demo_changes (change_id STRING, option STRING, hcp_id STRING, "
                        "detail STRING, applied_at TIMESTAMP, reverted BOOL)")
        _TABLES_READY = True


def _check_hcp(hcp_id):
    if not HCP_RE.match(str(hcp_id or "")):
        raise ValueError("hcp_id must look like H100123")
    if not common.bq_query(f"SELECT 1 AS x FROM nba.raw_hcp_master WHERE hcp_id = '{hcp_id}'"):
        raise ValueError(f"{hcp_id} is not in the HCP master table")
    return hcp_id


def _log_change(option, hcp_id, detail):
    cid = uuid.uuid4().hex[:10]
    d = json.dumps(detail).replace("\\", "\\\\").replace("'", "\\'")
    common.bq_query("INSERT INTO nba.demo_changes (change_id, option, hcp_id, detail, applied_at, reverted) "
                    f"VALUES ('{cid}', '{option}', '{hcp_id}', '{d}', CURRENT_TIMESTAMP(), FALSE)")
    return cid


def active_changes():
    ensure_tables()
    ch = common.bq_query("SELECT change_id, option, hcp_id, detail, CAST(applied_at AS STRING) AS applied_at "
                         "FROM nba.demo_changes WHERE NOT reverted ORDER BY applied_at")
    return {"changes": ch}


# ------------------------------------------------------------------------------------------ options
def options():
    """What can be injected, with candidates taken from the current published recommendations."""
    ensure_tables()
    cands = lambda ch: common.bq_query(  # noqa: E731
        "SELECT hcp_id, priority_rank, segment FROM nba.recommendations_final "
        f"WHERE contact_flag AND final_channel = '{ch}' ORDER BY priority_rank LIMIT 6")
    weeks = [r["w"] for r in common.bq_query(
        f"SELECT DISTINCT CAST(week AS STRING) AS w FROM nba.raw_touch_log WHERE nbrx_2w IS NOT NULL "
        f"AND week <= DATE '{workflow.ORIGINAL_MAX_WEEK}' ORDER BY w")]
    return {
        "consent": {"title": "I. Consent withdrawal", "layer": "Layer 2",
            "what": "Set one HCP's email consent to 0 (they opted out of email).",
            "expect": "Layer 2 runs immediately on injection. That HCP's email is blocked and switched to the next-best "
                      "allowed channel. Gate 1: HOLD. Gate 2 gate: SKIP (already current).",
            "candidates": cands("email")},
        "rewind": {"title": "II. Rewind the model", "layer": "Layer 1 + Layer 2",
            "what": "Retrain Layer 1 only through an earlier week, as if the latest outcomes had not arrived yet.",
            "expect": "Gate 1: RETRAIN when 2 or more weeks are unseen (HOLD when only 1). After a retrain, Layer 2 runs "
                      "because the Layer 1 scores changed.",
            "choices": [{"weeks_back": wb, "model_cutoff": weeks[-1 - wb], "new_outcome_weeks": wb,
                         "gate1": "RETRAIN" if wb >= workflow.MIN_NEW_WEEKS else "HOLD"} for wb in (1, 2, 4, 8)]},
    }


# ---------------------------------------------------------------------------------------- injections
def inject_consent_withdrawal(hcp_id: str) -> dict[str, object]:
    ensure_tables()
    _check_hcp(hcp_id)
    before = common.bq_query(f"SELECT email_consent FROM nba.raw_hcp_segments WHERE hcp_id = '{hcp_id}'")
    if not before:
        raise ValueError(f"{hcp_id} has no segment row")
    if int(before[0]["email_consent"]) == 0:
        raise ValueError(f"{hcp_id} already has no email consent")
    common.bq_query(f"UPDATE nba.raw_hcp_segments SET email_consent = 0 WHERE hcp_id = '{hcp_id}'")
    cid = _log_change("consent", hcp_id, {"email_consent_before": int(before[0]["email_consent"])})
    out, meta = layer2.compute()
    layer2.publish(out)
    return {"option": "consent", "change_id": cid, "hcp_id": hcp_id,
            "layer2": layer2.summarize(out, meta),
            "summary": f"Set email consent to 0 for {hcp_id} (was {int(before[0]['email_consent'])})."}


def rewind_model(weeks_back):
    """Retrain Layer 1 through an earlier week and republish Layer 2, so the published state is consistently 'stale'."""
    ensure_tables()
    weeks_back = int(weeks_back)
    if weeks_back not in (1, 2, 4, 8):
        raise ValueError("weeks_back must be 1, 2, 4 or 8")
    weeks = [r["w"] for r in common.bq_query(
        f"SELECT DISTINCT CAST(week AS STRING) AS w FROM nba.raw_touch_log WHERE nbrx_2w IS NOT NULL "
        f"AND week <= DATE '{workflow.ORIGINAL_MAX_WEEK}' ORDER BY w")]
    cutoff = weeks[-1 - weeks_back]
    version = f"v0-thru-{cutoff}"
    workflow.retrain(cutoff, version)
    out, meta = layer2.compute()
    layer2.publish(out)
    _log_change("rewind", "-", {"weeks_back": weeks_back, "model_cutoff": cutoff, "model_version": version})
    return {"option": "rewind", "model_version": version, "model_cutoff": cutoff, "new_outcome_weeks": weeks_back,
            "summary": f"Layer 1 was retrained only through {cutoff} ({version}), so {weeks_back} outcome week(s) are unseen. "
                       f"Layer 2 was republished on it."}


# -------------------------------------------------------------------------------------------- reset
def reset():
    """Restore the production state exactly."""
    ensure_tables()
    steps = []
    for ch in common.bq_query("SELECT hcp_id, detail FROM nba.demo_changes WHERE NOT reverted AND option = 'consent'"):
        before = int(json.loads(ch["detail"])["email_consent_before"])
        common.bq_query(f"UPDATE nba.raw_hcp_segments SET email_consent = {before} WHERE hcp_id = '{ch['hcp_id']}'")
        steps.append(f"restored email consent for {ch['hcp_id']}")
    common.bq_query("UPDATE nba.demo_changes SET reverted = TRUE WHERE NOT reverted")
    workflow.refresh_features()
    ver = workflow.get_state()["layer1_model_version"]
    if ver != workflow.BASELINE_VERSION:
        workflow.retrain(workflow.ORIGINAL_MAX_WEEK, workflow.BASELINE_VERSION)
        steps.append(f"re-trained the production model ({workflow.BASELINE_VERSION}); it was {ver}")
    out, meta = layer2.compute()
    layer2.publish(out)
    steps.append("republished Layer 2")
    return {"summary": "Reset to production: " + "; ".join(steps) + ".", "steps": steps}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "reset":
        print(reset())
    elif cmd == "options":
        print(json.dumps(options(), indent=1, default=str)[:3000])
    else:
        print(__doc__)
