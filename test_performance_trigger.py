"""performance.py: the deterministic, performance-triggered retrain decision (WAIT / HOLD / RETRAIN / ATTENTION). Pure logic, offline.

  - outcome weeks after the model cutoff are cut into consecutive, non-overlapping 2-week windows; a trailing single week is never judged
  - a window is judged only with >= 500 rows, treated and control rows, selected contacts and a positive finite predicted uplift
  - two consecutive eligible windows with realized uplift below 50% of predicted -> RETRAIN (exactly 50% is not a breach)
  - a non-breach or an insufficient window breaks the sequence; a missing cutoff, an error or a non-finite estimate -> ATTENTION
  - the decision depends on the outcome windows and the cutoff only, so repeating it can never add a breach
  - the IPW estimate, consent masking and seeded bootstrap behave as in the old drift check; the demo simulation never mutates its input

Run:  python3 -I test_performance_trigger.py"""
from __future__ import annotations

import copy
import datetime as dt
import json
import sys
from typing import Any

sys.path.insert(0, ".")
import numpy as np
import pandas as pd
import performance as pf

PASSES, FAILS = 0, []
PROP = 0.25
CUTOFF = "2026-06-29"
FIRST_POST_WEEK = dt.date(2026, 7, 6)
ACTIONS = ["call", "email", "digital", "none"]
NAN, INF = float("nan"), float("inf")


def check(name: str, cond: Any, detail: Any = "") -> None:
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


def close(a: Any, b: float, tol: float = 1e-9) -> bool:
    return a is not None and abs(float(a) - b) <= tol


def raises(exc: type, fn: Any, *a: Any, **k: Any) -> bool:
    try:
        fn(*a, **k)
    except exc:
        return True
    except Exception:  # noqa: BLE001
        return False
    return False


# ------------------------------------------------------------------------------------------ builders (shared with test_trainer_decision)
def week_list(n: int, start: dt.date = FIRST_POST_WEEK) -> list[str]:
    return [(start + dt.timedelta(weeks=i)).isoformat() for i in range(n)]


def estimate(**over: Any) -> dict:
    """A per-window estimate that is eligible and not in breach (predicted 1.0, realized 1.0), with overrides."""
    est = {"n_rows": 800, "selected_contacts": 240, "n_treated": 60, "n_control": 60,
           "predicted_uplift": 1.0, "realized_uplift": 1.0, "realized_ci95": [0.9, 1.1]}
    return {**est, **over}


def classified(weeks: list[str] | None = None, **over: Any) -> dict:
    return pf.classify_window(weeks or week_list(2), estimate(**over))


# one letter per complete window: B = eligible breach, O = eligible non-breach, I = insufficient (499 rows), X = invalid (NaN realized)
KINDS = {"B": {"realized_uplift": 0.1}, "O": {}, "I": {"n_rows": 499}, "X": {"realized_uplift": NAN, "realized_ci95": [NAN, NAN]}}


def windows_from(kinds: str, breach_realized: float = 0.1) -> list[dict]:
    ws = week_list(2 * len(kinds))
    kinds_map = {**KINDS, "B": {"realized_uplift": breach_realized}}
    return [pf.classify_window(ws[2 * i:2 * i + 2], estimate(**kinds_map[k])) for i, k in enumerate(kinds)]


def make_perf(kinds: str, cutoff: str | None = CUTOFF, latest: str | None = None, breach_realized: float = 0.1, **kw: Any) -> dict:
    wins = windows_from(kinds, breach_realized)
    return pf.decide(wins, cutoff, latest_outcome_week=latest or (wins[-1]["window_end"] if wins else cutoff), **kw)


def _effect(effect: Any, week: str) -> float:
    return effect[week] if isinstance(effect, dict) else effect


def outcome_frame(weeks: list[str], rows_per_week: int = 400, effect: Any = 1.0, baseline: float = 0.0) -> pd.DataFrame:
    """Randomized outcomes with a cyclic action pattern: realized uplift of a 'call' policy over the first 30% of a window equals
    `effect` when baseline is 0 (y = effect on a call, 0 otherwise). `effect` may be a float or {week: float}."""
    i = np.arange(rows_per_week)
    act = np.array(ACTIONS)[i % 4]
    return pd.concat([pd.DataFrame({"hcp_id": [f"H{k:03d}" for k in i], "week": wk, "action": act,
                                    "nbrx_2w": baseline + _effect(effect, wk) * (act == "call")}) for wk in weeks], ignore_index=True)


def call_uplift(rows: pd.DataFrame, predicted: float = 1.0) -> pd.DataFrame:
    return pd.DataFrame({"uplift_call": predicted, "uplift_email": 0.0, "uplift_digital": 0.0}, index=rows.index)


# ------------------------------------------------------------------------------------------ tests
def test_constants() -> None:
    check("constants are the provisional demo settings",
          (pf.WINDOW_WEEKS, pf.MIN_WINDOW_ROWS, pf.BREACH_RATIO, pf.REQUIRED_BREACHES, pf.CONTACT_SHARE, pf.BOOTSTRAP_DRAWS)
          == (2, 500, 0.5, 2, 0.30, 200))
    check("the four decisions", set(pf.DECISIONS) == {"WAIT", "HOLD", "RETRAIN", "ATTENTION"} and len(pf.DECISIONS) == 4, pf.DECISIONS)
    check("the threshold is reported as data", pf.THRESHOLD == {"breach_ratio": 0.5, "required_consecutive_windows": 2,
                                                                "window_weeks": 2, "min_window_rows": 500}, pf.THRESHOLD)
    check("the caveat says what the estimate is and is not",
          all(s in pf.CAVEAT for s in ("simplified policy", "Layer 2", "serialized champion")), pf.CAVEAT)
    check("two simulation scenarios, degraded (scale 0) and healthy (scale 3)",
          set(pf.SCENARIOS) == {"degraded", "healthy"} and pf.SCENARIOS["degraded"]["effect_scale"] == 0.0
          and pf.SCENARIOS["healthy"]["effect_scale"] == 3.0 and all(isinstance(v["label"], str) and v["label"] for v in pf.SCENARIOS.values()),
          pf.SCENARIOS)


def test_split_windows() -> None:
    wk = week_list(6)
    check("six weeks make three windows and no leftover", pf.split_windows(wk) == ([wk[0:2], wk[2:4], wk[4:6]], []), pf.split_windows(wk))
    check("an odd trailing week is a partial window, not a window", pf.split_windows(wk[:5]) == ([wk[0:2], wk[2:4]], [wk[4]]))
    check("one week is only a partial window", pf.split_windows(wk[:1]) == ([], [wk[0]]))
    check("no weeks, no windows", pf.split_windows([]) == ([], []))
    check("input is sorted and deduplicated", pf.split_windows([wk[3], wk[0], wk[1], wk[1], wk[2]]) == ([wk[0:2], wk[2:4]], []))
    wins, _ = pf.split_windows(wk)
    check("windows are consecutive and never overlap", sum(wins, []) == wk and all(len(w) == 2 for w in wins))
    check("the window size can be changed", pf.split_windows(wk, 3) == ([wk[0:3], wk[3:6]], []))


def test_classify_window() -> None:
    w = classified()
    check("evidence carries the dates and counts",
          (w["window_start"], w["window_end"], w["weeks"]) == (week_list(2)[0], week_list(2)[1], week_list(2))
          and (w["n_rows"], w["selected_contacts"], w["n_treated"], w["n_control"]) == (800, 240, 60, 60), w)
    check("an eligible window reports its ratio, the threshold uplift and no breach",
          w["status"] == "eligible" and w["breach"] is False and close(w["ratio"], 1.0) and close(w["threshold_uplift"], 0.5)
          and isinstance(w["reason"], str) and w["reason"], w)
    check("unrounded uplift is kept", classified(predicted_uplift=1.23456789012, realized_uplift=0.98765432101)["predicted_uplift"] == 1.23456789012)
    check("below half is a breach", classified(realized_uplift=0.4)["breach"] is True)
    check("exactly half is NOT a breach", classified(predicted_uplift=1.0, realized_uplift=0.5)["breach"] is False)
    check("exactly half of another size is NOT a breach", classified(predicted_uplift=0.5, realized_uplift=0.25)["breach"] is False)
    check("just under half is a breach", classified(predicted_uplift=2.0, realized_uplift=0.999999)["breach"] is True)
    check("just over half is not a breach", classified(predicted_uplift=2.0, realized_uplift=1.000001)["breach"] is False)
    check("a negative realized uplift is a breach", classified(realized_uplift=-0.3)["breach"] is True)
    check("realized above predicted is not a breach", classified(realized_uplift=3.0)["breach"] is False)
    check("the ratio is realized over predicted", close(classified(predicted_uplift=2.0, realized_uplift=0.5)["ratio"], 0.25))

    for label, over in (("499 rows", {"n_rows": 499}), ("no selected contacts", {"selected_contacts": 0}), ("no treated rows", {"n_treated": 0}),
                        ("no control rows", {"n_control": 0}), ("zero predicted uplift", {"predicted_uplift": 0.0}),
                        ("negative predicted uplift", {"predicted_uplift": -0.2}),
                        ("499 rows even with a missing estimate", {"n_rows": 499, "realized_uplift": NAN})):
        c = classified(**over)
        check(f"{label}: insufficient, no breach decided", c["status"] == "insufficient" and c["breach"] is None, c)
    check("exactly 500 rows is enough", classified(n_rows=500)["status"] == "eligible")
    check("no selected contacts with a NaN estimate is insufficient (counts are checked first)",
          classified(selected_contacts=0, predicted_uplift=NAN, realized_uplift=NAN)["status"] == "insufficient")
    for label, over in (("NaN predicted", {"predicted_uplift": NAN}), ("infinite predicted", {"predicted_uplift": INF}),
                        ("NaN realized", {"realized_uplift": NAN}), ("infinite realized", {"realized_uplift": INF}),
                        ("negative infinite realized", {"realized_uplift": -INF})):
        c = classified(**over)
        check(f"{label} with enough rows: invalid, no breach decided", c["status"] == "invalid" and c["breach"] is None, c)
    check("non-finite numbers are stored as None", classified(predicted_uplift=NAN)["predicted_uplift"] is None
          and classified(realized_uplift=INF)["realized_uplift"] is None)
    check("the whole evidence is JSON-safe even with non-finite values",
          bool(json.dumps([classified(**KINDS["X"]), classified(predicted_uplift=NAN)], allow_nan=False)))


def test_decide() -> None:
    cases = [("", "WAIT"), ("I", "WAIT"), ("O", "HOLD"), ("B", "HOLD"), ("BB", "RETRAIN"), ("BO", "HOLD"), ("BOB", "HOLD"),
             ("BIB", "HOLD"), ("BI", "WAIT"), ("OI", "WAIT"), ("OBB", "RETRAIN"), ("IBB", "RETRAIN"), ("BOBB", "RETRAIN"),
             ("BIBB", "RETRAIN"), ("BBO", "RETRAIN"), ("BBI", "RETRAIN"), ("BBB", "RETRAIN"),
             ("X", "ATTENTION"), ("OX", "ATTENTION"), ("XBB", "ATTENTION"), ("BBX", "ATTENTION")]
    for kinds, want in cases:
        got = make_perf(kinds)["decision"]
        check(f"windows '{kinds or '-'}' -> {want}", got == want, got)
    check("two eligible breaches in two distinct windows are needed: one breach alone only holds", make_perf("B")["decision"] == "HOLD")
    check("a non-breach resets the sequence", make_perf("BOB")["consecutive_breaches"] == 1)
    check("an insufficient window breaks 'consecutive'", make_perf("BIB")["consecutive_breaches"] == 1 and make_perf("BI")["consecutive_breaches"] == 0)
    check("streak counts at the end", [make_perf(k)["consecutive_breaches"] for k in ("O", "B", "OB", "BB")] == [0, 1, 1, 2])
    d = make_perf("BOBB")
    check("RETRAIN names the two breaching windows",
          d["triggered_by"] == [d["windows"][2]["window_end"], d["windows"][3]["window_end"]], d["triggered_by"])
    check("no trigger, no triggered_by", all(make_perf(k)["triggered_by"] == [] for k in ("", "O", "B", "BO", "BOB")))

    # the precedence: ATTENTION never retrains, whatever the windows say
    check("a missing cutoff is ATTENTION even with two breaches", pf.decide(windows_from("BB"), None)["decision"] == "ATTENTION")
    check("a missing cutoff with no windows is ATTENTION", pf.decide([], None)["decision"] == "ATTENTION")
    e = pf.decide(windows_from("BB"), CUTOFF, error="bq down")
    check("an error is ATTENTION even with two breaches, and is carried", e["decision"] == "ATTENTION" and e["error"] == "bq down", e)
    check("an error with no windows is ATTENTION", pf.decide([], CUTOFF, error="boom")["decision"] == "ATTENTION")
    check("an invalid window blocks a retrain that two breaches would trigger", make_perf("BBX")["decision"] == "ATTENTION")

    # the shape
    d = make_perf("BO", latest="2026-07-27")
    check("the decision has every documented key",
          {"decision", "reason", "cutoff", "latest_outcome_week", "threshold", "windows", "partial_weeks", "consecutive_breaches",
           "triggered_by", "caveat", "simulated", "error", "evidence_id"} <= set(d), sorted(d))
    check("it echoes the cutoff, latest week, threshold and caveat",
          d["cutoff"] == CUTOFF and d["latest_outcome_week"] == "2026-07-27" and d["threshold"] == pf.THRESHOLD and d["caveat"] == pf.CAVEAT)
    check("by default nothing is simulated and there is no error", d["simulated"] is None and d["error"] is None)
    check("it explains itself in words", isinstance(d["reason"], str) and len(d["reason"]) > 10, d["reason"])
    check("the windows are returned as given", d["windows"] == windows_from("BO"))
    check("an evidence id is a non-empty string", isinstance(d["evidence_id"], str) and d["evidence_id"])
    check("the decision is JSON-safe", bool(json.dumps(make_perf("BBX"), allow_nan=False)))
    p = make_perf("BO", partial_weeks=["2026-07-27"])
    check("a partial window is reported but never judged", p["partial_weeks"] == ["2026-07-27"] and p["decision"] == "HOLD" and len(p["windows"]) == 2)
    check("a partial week alone is only a WAIT", pf.decide([], CUTOFF, partial_weeks=["2026-07-06"])["decision"] == "WAIT")
    check("no partial weeks by default", make_perf("O")["partial_weeks"] in ([], None))

    # repeated decisions
    wins = windows_from("BB")
    before = copy.deepcopy(wins)
    first, second = pf.decide(wins, CUTOFF, latest_outcome_week="2026-07-27"), pf.decide(wins, CUTOFF, latest_outcome_week="2026-07-27")
    check("deciding twice on the same evidence gives the same answer, with no extra breach", first == second and first["consecutive_breaches"] == 2)
    check("decide does not mutate its windows", wins == before)
    check("a repeated single breach never becomes a retrain",
          all(pf.decide(windows_from("B"), CUTOFF)["decision"] == "HOLD" for _ in range(5)))


def test_evidence_id() -> None:
    base = make_perf("BB", latest="2026-07-20")
    same = make_perf("BB", latest="2026-07-20")
    check("identical evidence gives an identical id", base["evidence_id"] == same["evidence_id"] and pf.evidence_id(base) == base["evidence_id"])
    check("the id ignores which dict object it came from", pf.evidence_id(copy.deepcopy(base)) == base["evidence_id"])

    def changed(**over: Any) -> str:
        d = copy.deepcopy(base)
        d.update(over)
        return pf.evidence_id(d)

    def with_window(i: int, **over: Any) -> str:
        d = copy.deepcopy(base)
        d["windows"][i].update(over)
        return pf.evidence_id(d)

    check("a new cutoff changes the id", changed(cutoff="2026-07-06") != base["evidence_id"])
    check("a newer outcome week changes the id", changed(latest_outcome_week="2026-07-27") != base["evidence_id"])
    check("simulating changes the id", changed(simulated={"scenario": "degraded", "label": "x", "note": "y"}) != base["evidence_id"])
    check("different scenarios give different ids",
          changed(simulated={"scenario": "degraded", "label": "x", "note": "y"}) != changed(simulated={"scenario": "healthy", "label": "x", "note": "y"}))
    check("a different realized uplift changes the id", with_window(1, realized_uplift=0.11) != base["evidence_id"])
    check("a different predicted uplift changes the id", with_window(0, predicted_uplift=1.05) != base["evidence_id"])
    check("a different row count changes the id", with_window(0, n_rows=801) != base["evidence_id"])
    check("a different window changes the id", with_window(0, window_end="2026-07-20") !=base["evidence_id"])
    check("an extra window changes the id", make_perf("BBB", latest="2026-07-20")["evidence_id"] != base["evidence_id"])


def small_frame() -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray]:
    """25 rows: call is best everywhere, so the top 30% (7 rows) are rows 0-6. Non-selected rows are huge 'call' rows that must be ignored."""
    n = 25
    i = np.arange(n)
    best = 2.0 - 0.1 * i
    rows = pd.DataFrame({"hcp_id": [f"H{k // 2}" for k in i], "week": [week_list(2)[k % 2] for k in i],
                         "action": ["call", "call", "none", "none", "email", "digital", "call"] + ["call"] * (n - 7),
                         "nbrx_2w": [4, 2, 1, 3, 5, 6, 3] + [100] * (n - 7)})
    return rows, pd.DataFrame({"uplift_call": best, "uplift_email": best - 0.5, "uplift_digital": best - 1.0}), np.ones(n, dtype=int)


def consent_frame() -> tuple[pd.DataFrame, pd.DataFrame]:
    """15 rows, email is best everywhere (top 4 selected); row 0 is a huge email outcome."""
    n = 15
    i = np.arange(n)
    rows = pd.DataFrame({"hcp_id": [f"H{k}" for k in i], "week": week_list(1)[0], "action": "email", "nbrx_2w": [100] + [2] * (n - 1)})
    return rows, pd.DataFrame({"uplift_call": 1.0, "uplift_email": 3.0 - 0.1 * i, "uplift_digital": 0.5})


def test_estimate_window() -> None:
    rows, up, consent = small_frame()
    est = pf.estimate_window(rows, up, consent, prop=PROP, seed=7)
    check("it returns every documented key", {"n_rows", "selected_contacts", "n_treated", "n_control", "predicted_uplift", "realized_uplift",
                                              "realized_ci95"} <= set(est), sorted(est))
    check("the top 30% with a positive best uplift are selected (7 of 25)", est["n_rows"] == 25 and est["selected_contacts"] == 7, est)
    check("treated = selected rows that got the chosen channel; control = selected rows with no action", (est["n_treated"], est["n_control"]) == (3, 2), est)
    check("predicted uplift is the mean best uplift over the selected rows", close(est["predicted_uplift"], 1.7), est["predicted_uplift"])
    check("realized uplift is the inverse-propensity estimate: (16+8-4-12+0+0+12)/7", close(est["realized_uplift"], 20 / 7), est["realized_uplift"])
    ci = est["realized_ci95"]
    check("the confidence interval is a [low, high] pair", isinstance(ci, (list, tuple)) and len(ci) == 2 and ci[0] <= ci[1], ci)
    check("it does not mutate its inputs", list(rows.columns) == ["hcp_id", "week", "action", "nbrx_2w"] and list(up.columns) == ["uplift_call", "uplift_email", "uplift_digital"])

    # the propensity is a parameter
    est2 = pf.estimate_window(rows, up, consent, prop=0.5, seed=7)
    check("realized uplift scales with 1/propensity", close(est2["realized_uplift"], 10 / 7), est2["realized_uplift"])

    # consent masking
    crows, cup = consent_frame()
    allowed = pf.estimate_window(crows, cup, np.ones(15, dtype=int), prop=PROP, seed=1)
    masked = pf.estimate_window(crows, cup, np.array([0] + [1] * 14), prop=PROP, seed=1)
    check("with consent, email is best and the top 4 rows are selected", allowed["selected_contacts"] == 4 and close(allowed["predicted_uplift"], 2.85)
          and close(allowed["realized_uplift"], 106.0), allowed)
    check("without consent the HCP's email is ruled out: they drop out of the selection", masked["selected_contacts"] == 4
          and close(masked["predicted_uplift"], 2.75) and close(masked["realized_uplift"], 8.0), masked)
    check("masking one HCP does not touch the others", pf.estimate_window(crows, cup, np.ones(15, dtype=int), prop=PROP, seed=1)["predicted_uplift"] == allowed["predicted_uplift"])

    # nothing worth contacting
    neg = pd.DataFrame({"uplift_call": -1.0, "uplift_email": -2.0, "uplift_digital": -3.0}, index=rows.index)
    none_sel = pf.estimate_window(rows, neg, consent, prop=PROP, seed=7)
    check("no positive uplift anywhere: no contacts selected, and the window is only insufficient",
          none_sel["selected_contacts"] == 0 and pf.classify_window(week_list(2), none_sel)["status"] == "insufficient", none_sel)

    # the seeded bootstrap
    big = outcome_frame(week_list(2))
    def run(**kw: Any) -> dict:
        return pf.estimate_window(big, call_uplift(big), np.ones(len(big), dtype=int), prop=PROP, **kw)

    a, b, c = run(seed=3), run(seed=3), run(seed=4)
    check("the cyclic design recovers its effect exactly", (a["n_rows"], a["selected_contacts"], a["n_treated"], a["n_control"]) == (800, 240, 60, 60)
          and close(a["realized_uplift"], 1.0) and close(a["predicted_uplift"], 1.0), a)
    check("the same seed gives the same interval", a["realized_ci95"] == b["realized_ci95"])
    check("a different seed gives a different interval", a["realized_ci95"] != c["realized_ci95"], (a["realized_ci95"], c["realized_ci95"]))
    check("the interval brackets the estimate", a["realized_ci95"][0] <= a["realized_uplift"] <= a["realized_ci95"][1], a)
    d = run(seed=3, draws=20)
    check("the number of bootstrap draws is a parameter and does not move the point estimate", close(d["realized_uplift"], a["realized_uplift"]))


def sim_frame() -> pd.DataFrame:
    """Two pre-cutoff weeks, the cutoff week itself and two post-cutoff weeks, with a non-zero baseline."""
    weeks = ["2026-06-15", "2026-06-22", CUTOFF, "2026-07-06", "2026-07-13"]
    return pd.DataFrame([{"hcp_id": f"H{j}", "week": wk, "action": ACTIONS[(j + w) % 4], "nbrx_2w": float((3 * j + 5 * w) % 7 + 1)}
                         for w, wk in enumerate(weeks) for j in range(8)])


def test_simulate_outcomes() -> None:
    df = sim_frame()
    before = df.copy(deep=True)
    post = (df.week > CUTOFF)
    c = df[post & (df.action == "none")].nbrx_2w.mean()
    for scenario, scale in (("degraded", 0.0), ("healthy", 3.0)):
        out = pf.simulate_outcomes(df, CUTOFF, scenario)
        touched = post & (df.action != "none")
        check(f"{scenario}: the input frame is never mutated", df.equals(before))
        check(f"{scenario}: it returns a copy", out is not df and len(out) == len(df))
        check(f"{scenario}: post-cutoff treated rows follow y' = c + scale * (y - c)",
              np.allclose(out.loc[touched, "nbrx_2w"].values, c + scale * (df.loc[touched, "nbrx_2w"].values - c)), out.loc[touched, "nbrx_2w"].tolist())
        check(f"{scenario}: rows at or before the cutoff are unchanged", (out.loc[~post, "nbrx_2w"].values == df.loc[~post, "nbrx_2w"].values).all())
        check(f"{scenario}: 'none' rows are unchanged", (out.loc[df.action == "none", "nbrx_2w"].values == df.loc[df.action == "none", "nbrx_2w"].values).all())
        check(f"{scenario}: every other column is unchanged",
              out[["hcp_id", "week", "action"]].equals(df[["hcp_id", "week", "action"]]) and list(out.columns) == list(df.columns))
        check(f"{scenario}: it is deterministic", out.equals(pf.simulate_outcomes(df, CUTOFF, scenario)))
        out.loc[:, "nbrx_2w"] = -999.0
        check(f"{scenario}: editing the result leaves the source alone", df.equals(before))
    degraded = pf.simulate_outcomes(df, CUTOFF, "degraded")
    check("degraded collapses every post-cutoff treated outcome onto the control mean",
          np.allclose(degraded.loc[post & (df.action != "none"), "nbrx_2w"], c))
    check("an unknown scenario raises ValueError and changes nothing", raises(ValueError, pf.simulate_outcomes, df, CUTOFF, "optimistic") and df.equals(before))


def pipeline(df: pd.DataFrame, cutoff: str, scenario: str | None = None) -> dict:
    """Window, estimate and decide on `df` the way the workflow does, with a constant predicted uplift of 1.0 for 'call'."""
    data = pf.simulate_outcomes(df, cutoff, scenario) if scenario else df
    post = sorted(w for w in data.week.unique() if w > cutoff)
    wins, partial = pf.split_windows(post)
    out = []
    for ws in wins:
        rows = data[data.week.isin(ws)].reset_index(drop=True)
        est = pf.estimate_window(rows, call_uplift(rows), np.ones(len(rows), dtype=int), prop=PROP, seed=42)
        out.append(pf.classify_window(ws, est))
    return pf.decide(out, cutoff, partial_weeks=partial, latest_outcome_week=post[-1] if post else None)


def test_pipeline() -> None:
    pre = ["2026-06-22", CUTOFF]
    post4 = week_list(4)
    healthy = outcome_frame(pre + post4, effect=1.0)
    failing = outcome_frame(pre + post4, effect=0.0)
    before = healthy.copy(deep=True)
    ok = pipeline(healthy, CUTOFF)
    check("healthy outcomes: HOLD (two windows, no breach)",
          ok["decision"] == "HOLD" and len(ok["windows"]) == 2 and not any(w["breach"] for w in ok["windows"]), ok["decision"])
    d = pipeline(failing, CUTOFF)
    check("failing outcomes over four new weeks: RETRAIN, with both windows in breach",
          d["decision"] == "RETRAIN" and [w["breach"] for w in d["windows"]] == [True, True], d["decision"])
    check("the evidence is eligible and unrounded", all(w["status"] == "eligible" and w["n_rows"] == 800 and close(w["predicted_uplift"], 1.0)
                                                         and close(w["realized_uplift"], 0.0) for w in d["windows"]))
    check("repeating the evaluation gives the same decision, evidence and id", pipeline(failing, CUTOFF) == d)

    # how many new weeks are needed
    for n, want in ((1, "WAIT"), (2, "HOLD"), (3, "HOLD"), (4, "RETRAIN"), (5, "RETRAIN")):
        got = pipeline(outcome_frame(pre + week_list(n), effect=0.0), CUTOFF)
        check(f"failing outcomes with {n} new week(s): {want}", got["decision"] == want, got["decision"])
    odd = pipeline(outcome_frame(pre + week_list(3), effect=0.0), CUTOFF)
    check("a third week is only a partial window", odd["partial_weeks"] == week_list(3)[2:] and len(odd["windows"]) == 1)

    # a window with too little data is not judged
    thin = pipeline(outcome_frame(pre + post4, rows_per_week=100, effect=0.0), CUTOFF)
    check("windows under 500 rows are insufficient, so WAIT", thin["decision"] == "WAIT" and all(w["status"] == "insufficient" for w in thin["windows"]), thin["decision"])

    # a recovery in between resets the sequence
    mixed = outcome_frame(pre + post4, effect={**{w: 0.0 for w in pre}, post4[0]: 0.0, post4[1]: 0.0, post4[2]: 1.0, post4[3]: 1.0})
    check("breach then recovery: HOLD, sequence reset", pipeline(mixed, CUTOFF)["decision"] == "HOLD")

    # the demo simulation
    deg, heal = pipeline(healthy, CUTOFF, "degraded"), pipeline(healthy, CUTOFF, "healthy")
    check("simulated degraded performance: both windows breach, RETRAIN", deg["decision"] == "RETRAIN" and all(w["breach"] for w in deg["windows"]), deg["decision"])
    check("healthy outcomes stay HOLD under the healthy scenario, with realized above predicted",
          heal["decision"] == "HOLD" and all(w["breach"] is False and w["realized_uplift"] > w["predicted_uplift"] for w in heal["windows"]), heal["decision"])
    weak = outcome_frame(pre + post4, effect=0.3)
    check("weak real outcomes breach, and the healthy scenario lifts them out of breach",
          pipeline(weak, CUTOFF)["decision"] == "RETRAIN" and pipeline(weak, CUTOFF, "healthy")["decision"] == "HOLD")
    check("simulating never touches the source outcomes", healthy.equals(before))


def main() -> int:
    for t in (test_constants, test_split_windows, test_classify_window, test_decide, test_evidence_id, test_estimate_window,
              test_simulate_outcomes, test_pipeline):
        t()
    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
