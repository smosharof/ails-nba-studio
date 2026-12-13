"""Performance-triggered retraining: the pure decision logic (numpy and pandas only; no BigQuery, no workflow import).

Outcome weeks after the model's training cutoff are cut into consecutive, non-overlapping blocks of WINDOW_WEEKS weeks.
Each complete block is scored with the model trained through the cutoff: predicted uplift per selected contact versus the
uplift realized in the randomized outcomes (an IPW estimate with an HCP-clustered bootstrap interval). A window breaches
when realized uplift is below BREACH_RATIO of predicted. REQUIRED_BREACHES consecutive breaching windows -> RETRAIN.

  WAIT       not enough usable data yet (no complete window, or the newest complete window is not evaluable)
  HOLD       the newest window is evaluable and the retrain trigger has not fired
  RETRAIN    two consecutive eligible windows breached
  ATTENTION  no cutoff, an evaluation error, or an invalid estimate: a person must look; never retrains

The decision depends only on the outcome windows and the cutoff, so previewing or running again cannot add breaches.
The thresholds are provisional demo settings, not a validated sign of model failure, and the estimate is for a simplified
policy: it does not reproduce every Layer 2 rule or load a serialized champion.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Optional

import numpy as np
import pandas as pd

WINDOW_WEEKS = 2
MIN_WINDOW_ROWS = 500
BREACH_RATIO = 0.5
REQUIRED_BREACHES = 2
CONTACT_SHARE = 0.30
BOOTSTRAP_DRAWS = 200
CHANNELS = ["call", "email", "digital"]

DECISIONS = ("WAIT", "HOLD", "RETRAIN", "ATTENTION")
THRESHOLD = {"breach_ratio": BREACH_RATIO, "required_consecutive_windows": REQUIRED_BREACHES,
             "window_weeks": WINDOW_WEEKS, "min_window_rows": MIN_WINDOW_ROWS}
THRESHOLD_TEXT = (f"Rule: retrain when realized uplift is below {BREACH_RATIO:.0%} of predicted in {REQUIRED_BREACHES} consecutive "
                  f"{WINDOW_WEEKS}-week windows of at least {MIN_WINDOW_ROWS} randomized rows each (a provisional demo threshold, "
                  f"not a validated sign of model failure).")
CAVEAT = ("Estimate for a simplified policy: it scores the model rebuilt through its cutoff, applies the live email-consent "
          "rule and the 30% contact budget, and does not reproduce every Layer 2 rule or load a serialized champion. "
          "The threshold is a provisional demo setting, not a validated indication of model failure.")
SCENARIOS = {
    "degraded": {"label": "Degraded: the model's channels no longer work", "effect_scale": 0.0},
    "healthy": {"label": "Healthy: the model's channels work better than predicted", "effect_scale": 3.0},
}


def _finite(x: object) -> bool:
    return x is not None and math.isfinite(x)


def _clean(x: object) -> Optional[float]:
    """A float for JSON, or None when it is missing or not finite."""
    return float(x) if _finite(x) else None


def split_windows(weeks: list[str], window_weeks: int = WINDOW_WEEKS) -> tuple[list[list[str]], list[str]]:
    """Sorted, de-duplicated weeks -> (complete windows of `window_weeks`, leftover weeks of the unfinished window)."""
    ordered = sorted(set(weeks))
    cut = len(ordered) - len(ordered) % window_weeks
    return [ordered[i:i + window_weeks] for i in range(0, cut, window_weeks)], ordered[cut:]


def estimate_window(rows: pd.DataFrame, uplift: pd.DataFrame, consent: np.ndarray, *, prop: float, seed: int,
                    draws: int = BOOTSTRAP_DRAWS) -> dict:
    """Predicted vs realized uplift per selected contact for one window (unrounded; NaN when it cannot be computed).

    `uplift` has uplift_call/uplift_email/uplift_digital aligned by position with `rows`; email is ruled out where
    `consent` is 0 (the policy Layer 2 executes). A row is selected when its best uplift ranks in the top CONTACT_SHARE
    and is positive. Realized uplift per row is the IPW term ((action == chosen) - (action == none)) * outcome / prop;
    both are averaged over selected contacts, with a bootstrap over HCPs for the 95% interval of the realized value."""
    n = len(rows)
    up = uplift[[f"uplift_{c}" for c in CHANNELS]].to_numpy(dtype=float).copy()
    up[np.asarray(consent) == 0, CHANNELS.index("email")] = -np.inf
    best, chosen = up.max(axis=1), np.array(CHANNELS)[up.argmax(axis=1)]
    selected = (pd.Series(best).rank(ascending=False, method="first").to_numpy() / max(n, 1) <= CONTACT_SHARE) & (best > 0)
    y, action = rows["nbrx_2w"].to_numpy(dtype=float), rows["action"].to_numpy()
    realized = (((action == chosen) * y) - ((action == "none") * y)) / prop
    per_row = np.column_stack([selected, np.where(selected, realized, 0.0), np.where(selected, best, 0.0)]).astype(float)
    _, group = np.unique(rows["hcp_id"].to_numpy(), return_inverse=True)
    by_hcp = np.zeros((group.max() + 1 if n else 0, 3))
    np.add.at(by_hcp, group, per_row)

    def ratios(sums: np.ndarray) -> np.ndarray:
        with np.errstate(divide="ignore", invalid="ignore"):
            return sums[..., 1:] / sums[..., :1]       # [realized, predicted] per selected contact

    out = {"n_rows": int(n), "selected_contacts": int(selected.sum()),
           "n_treated": int((selected & (action == chosen)).sum()), "n_control": int((selected & (action == "none")).sum()),
           "predicted_uplift": float("nan"), "realized_uplift": float("nan"), "realized_ci95": None}
    if not selected.any():
        return out
    out["realized_uplift"], out["predicted_uplift"] = (float(v) for v in ratios(by_hcp.sum(axis=0)))
    pick = np.random.default_rng(seed).integers(0, len(by_hcp), (draws, len(by_hcp)))
    boot = ratios(by_hcp[pick].sum(axis=1))[:, 0]
    if np.isfinite(boot).any():
        out["realized_ci95"] = [float(v) for v in np.nanpercentile(boot, [2.5, 97.5])]
    return out


def classify_window(weeks: list[str], est: dict) -> dict:
    """Turn an estimate into the evidence dict for one window: status (eligible, insufficient, invalid), breach and reason."""
    pred, real = est["predicted_uplift"], est["realized_uplift"]
    ci = est.get("realized_ci95")
    evidence = {"window_start": weeks[0], "window_end": weeks[-1], "weeks": list(weeks), "n_rows": est["n_rows"],
                "selected_contacts": est["selected_contacts"], "n_treated": est["n_treated"], "n_control": est["n_control"],
                "predicted_uplift": _clean(pred), "realized_uplift": _clean(real),
                "realized_ci95": [_clean(v) for v in ci] if ci else None, "ratio": None,
                "threshold_uplift": _clean(BREACH_RATIO * pred) if _finite(pred) else None,
                "status": "insufficient", "breach": None, "reason": ""}
    gaps = [msg for ok, msg in [
        (est["n_rows"] >= MIN_WINDOW_ROWS, f"only {est['n_rows']} randomized rows (needs {MIN_WINDOW_ROWS})"),
        (est["selected_contacts"] > 0, "no contacts selected"),
        (est["n_treated"] > 0 and est["n_control"] > 0, f"no usable treated/control rows among the selected contacts "
                                                        f"({est['n_treated']} treated, {est['n_control']} control)")] if not ok]
    if gaps:
        evidence["reason"] = "Not enough data: " + "; ".join(gaps) + "."
    elif not (_finite(pred) and _finite(real)):
        evidence.update(status="invalid", reason="The predicted or realized uplift is not a finite number.")
    elif pred <= 0:
        evidence["reason"] = f"Not evaluable: predicted uplift is not positive ({pred:.4g})."
    else:
        breach = real < BREACH_RATIO * pred
        evidence.update(status="eligible", breach=bool(breach), ratio=float(real / pred),
                        reason=(f"Realized uplift {real:.3f} is {real / pred:.0%} of predicted {pred:.3f}, "
                                f"{'below' if breach else 'not below'} the {BREACH_RATIO:.0%} threshold."))
    return evidence


def _span(w: dict) -> str:
    return f"{w['window_start']} to {w['window_end']}"


def decide(windows: list[dict], cutoff: Optional[str], *, partial_weeks: Optional[list[str]] = None,
           latest_outcome_week: Optional[str] = None, error: Optional[str] = None,
           simulated: Optional[dict] = None) -> dict:
    """The decision (WAIT, HOLD, RETRAIN or ATTENTION) from the complete outcome windows and the model cutoff alone.

    Windows are scanned oldest first with a streak of consecutive eligible breaches: a non-breach or an insufficient
    window resets it, and the first time it reaches REQUIRED_BREACHES the decision is RETRAIN. Any invalid window,
    missing cutoff or error is ATTENTION, which never retrains."""
    streak, trigger_at = 0, None
    for i, w in enumerate(windows):
        streak = streak + 1 if w.get("breach") else 0
        if streak == REQUIRED_BREACHES and trigger_at is None:
            trigger_at = i
    triggered_windows = windows[trigger_at - REQUIRED_BREACHES + 1:trigger_at + 1] if trigger_at is not None else []
    triggered = [w["window_end"] for w in triggered_windows]
    last = windows[-1] if windows else None
    ratios = [f"{w['ratio']:.0%}" for w in triggered_windows]
    invalid = [w for w in windows if w.get("status") == "invalid"]
    if cutoff is None or error:
        decision = "ATTENTION"
        reason = (f"The evaluation could not be completed ({error}). The model is not retrained until a person looks."
                  if error else "The current model has no training cutoff, so its performance cannot be measured. "
                                "The model is not retrained until a person looks.")
    elif invalid:
        decision = "ATTENTION"
        reason = (f"The estimate for the window {_span(invalid[0])} is not a finite number, so the evidence cannot be trusted. "
                  f"The model is not retrained until a person looks.")
    elif triggered_windows:
        decision = "RETRAIN"
        reason = (f"Realized uplift was below {BREACH_RATIO:.0%} of predicted in {REQUIRED_BREACHES} consecutive "
                  f"{WINDOW_WEEKS}-week windows ending {' and '.join(triggered)} (realized/predicted "
                  f"{' and '.join(ratios)}).")
    elif last is None:
        decision = "WAIT"
        reason = (f"Fewer than {WINDOW_WEEKS} outcome weeks have arrived after the cutoff ({cutoff}), so no complete "
                  f"{WINDOW_WEEKS}-week window can be evaluated yet.")
    elif last.get("status") != "eligible":
        decision = "WAIT"
        reason = f"The newest complete window ({_span(last)}) cannot be evaluated yet. {last['reason']}"
    else:
        decision = "HOLD"
        reason = (f"The model is kept. Newest window ({_span(last)}): {last['reason']} "
                  f"{streak} of {REQUIRED_BREACHES} consecutive breaches needed to retrain.")
    result = {"decision": decision, "reason": reason, "cutoff": cutoff, "latest_outcome_week": latest_outcome_week,
              "threshold": THRESHOLD, "windows": windows, "partial_weeks": list(partial_weeks or []),
              "consecutive_breaches": streak, "triggered_by": triggered, "caveat": CAVEAT, "simulated": simulated,
              "error": error}
    return {**result, "evidence_id": evidence_id(result)}


def evidence_id(d: dict) -> str:
    """A stable fingerprint of the evidence behind a decision: same evidence, same id; any change, a new id."""
    sim = d.get("simulated")
    parts = {"cutoff": d.get("cutoff"), "latest": d.get("latest_outcome_week"),
             "simulated": sim.get("scenario") if isinstance(sim, dict) else sim,
             "windows": [[w["window_start"], w["window_end"], w["n_rows"], w["predicted_uplift"], w["realized_uplift"]]
                         for w in d.get("windows", [])]}
    return hashlib.sha1(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def simulate_outcomes(df: pd.DataFrame, cutoff: str, scenario: str) -> pd.DataFrame:
    """DEMO ONLY: a copy of the outcomes whose post-cutoff treated rows are rescaled around the untouched mean.

    y' = c + effect_scale * (y - c) for rows after the cutoff whose action is not "none", where c is the mean outcome of
    the post-cutoff "none" rows. Scale 0 removes the effect of contact; a larger scale exaggerates it. Rows at or before
    the cutoff and "none" rows are unchanged, and the input is never modified."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}; choose one of {sorted(SCENARIOS)}")
    out = df.copy()
    after = out["week"].astype(str) > str(cutoff)
    control = out.loc[after & (out["action"] == "none"), "nbrx_2w"]
    if control.empty:
        return out
    c, treated = float(control.mean()), after & (out["action"] != "none")
    out["nbrx_2w"] = out["nbrx_2w"].astype(float)
    out.loc[treated, "nbrx_2w"] = c + SCENARIOS[scenario]["effect_scale"] * (out.loc[treated, "nbrx_2w"] - c)
    return out
