#!/usr/bin/env python3
"""Demo data controls. Small, labelled, fully reversible changes to the SOURCE data so each part of
the workflow can be shown on demand:

  I   Consent withdrawal   set ONE HCP's email consent to 0
                           -> Layer 2 blocks email for that HCP
  II  Rewind the model     retrain Layer 1 only through an earlier week, as if the latest outcomes had
                           not arrived yet -> the outcomes after that week become "unseen", and Gate 1 decides from
                           how the model performs on them (a retrain needs at least 4 unseen weeks AND a performance drop)
  III Simulate performance DEMO ONLY: the Gate 1 evaluation runs on a transformed in-memory copy of the outcomes
                           (degraded or healthy). Source outcomes are never written; a retrain uses the real data.

Every change is recorded in nba.demo_changes (with the original value), and reset() restores the
production state exactly: consent restored, the production model re-trained if it was rewound, and
Layer 2 republished.
None of this touches the original course files.
"""
from __future__ import annotations

import json
import sys
import threading
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import consent  # noqa: E402
import layer2  # noqa: E402
import performance  # noqa: E402
import workflow  # noqa: E402

_TABLES_READY = False
REWIND_WEEKS = (1, 2, 4, 8)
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


def _log_change(option: str, hcp_id: str, detail: dict) -> str:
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
            "expect": "Layer 1 (the model) does not change. Layer 2 (the rules) republishes at once with no retraining: "
                      "that HCP's email is blocked and the channel switches to the next-best allowed one.",
            "candidates": cands("email")},
        "rewind": {"title": "II. Rewind the model", "layer": "Layer 1 + Layer 2",
            "what": "Retrain Layer 1 only through an earlier week, as if the latest outcomes had not arrived yet.",
            "expect": "Gate 1 now decides from measured performance, not from the number of new weeks: the rewound model is "
                      f"evaluated on the unseen outcomes in {performance.WINDOW_WEEKS}-week windows, and a retrain needs at least "
                      f"{performance.WINDOW_WEEKS * performance.REQUIRED_BREACHES} unseen weeks AND realized uplift below "
                      f"{performance.BREACH_RATIO:.0%} of predicted in {performance.REQUIRED_BREACHES} consecutive windows. "
                      "The result can be WAIT, HOLD or RETRAIN. After a retrain, Layer 2 runs because the Layer 1 scores changed.",
            "choices": [{"weeks_back": wb, "model_cutoff": weeks[-1 - wb], "new_outcome_weeks": wb,
                         "full_windows": wb // performance.WINDOW_WEEKS} for wb in REWIND_WEEKS]},
        "simulate": {"title": "III. Simulate model performance (demo only)", "layer": "Layer 1",
            "what": "Show Gate 1 what a degraded or a healthy model would look like, without changing any real data.",
            "expect": "The evaluation runs on a transformed in-memory copy of the outcomes, so the trigger evidence is "
                      "simulated and labelled SIMULATED. Source outcomes are never written, and a retrain afterwards uses the "
                      "real randomized data. Applies to the current model: combine it with II so there are unseen weeks. "
                      "Reset to production clears it.",
            "choices": [{"scenario": k, "label": v["label"]} for k, v in performance.SCENARIOS.items()]},
    }


# ---------------------------------------------------------------------------------------- injections
def inject_consent_withdrawal(hcp_id, progress=None):
    """Withdraw one HCP's email consent through the real rule (consent.withdraw) and log it so Reset can undo it."""
    ensure_tables()
    res = consent.withdraw(hcp_id, progress)
    cid = _log_change("consent", hcp_id, {"email_consent_before": res["email_consent_before"]})
    return {"option": "consent", "change_id": cid, **res}


def rewind_model(weeks_back):
    """Retrain Layer 1 through an earlier week and republish Layer 2, so the published state is consistently 'stale'."""
    ensure_tables()
    weeks_back = int(weeks_back)
    if weeks_back not in REWIND_WEEKS:
        raise ValueError("weeks_back must be " + ", ".join(map(str, REWIND_WEEKS[:-1])) + " or " + str(REWIND_WEEKS[-1]))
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
                       f"Layer 2 was republished on it. Gate 1 now evaluates the model on those weeks."}


def simulate_performance(scenario: str) -> dict:
    """DEMO ONLY: make Gate 1 evaluate a degraded or healthy model. Only a flag is stored (nba.demo_changes); outcomes are never
    written. A newer simulation supersedes an earlier one, and reset() clears it."""
    if scenario not in performance.SCENARIOS:
        raise ValueError("scenario must be " + " or ".join(performance.SCENARIOS))
    ensure_tables()
    common.bq_query("UPDATE nba.demo_changes SET reverted = TRUE WHERE NOT reverted AND option = 'simulation'")
    _log_change("simulation", "-", {"scenario": scenario})
    label = performance.SCENARIOS[scenario]["label"]
    return {"option": "simulate", "scenario": scenario,
            "summary": f"Simulated model performance is on: {label}. The Gate 1 evidence is simulated (an in-memory copy of "
                       f"the outcomes); source outcomes are unchanged and a retrain uses the real data."}


# -------------------------------------------------------------------------------------------- reset
def reset():
    """Restore the production state exactly."""
    ensure_tables()
    steps = []
    for ch in common.bq_query("SELECT hcp_id, detail FROM nba.demo_changes WHERE NOT reverted AND option = 'consent'"):
        before = int(json.loads(ch["detail"])["email_consent_before"])
        consent.set_consent(ch["hcp_id"], before)
        steps.append(f"restored email consent for {ch['hcp_id']}")
    if common.bq_query("SELECT change_id FROM nba.demo_changes WHERE NOT reverted AND option = 'simulation'"):
        steps.append("cleared the simulated model performance")
    common.bq_query("UPDATE nba.demo_changes SET reverted = TRUE WHERE NOT reverted")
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
