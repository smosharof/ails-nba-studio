"""Gate 1 is now a performance decision, not a two-week rule. Workflow, demo and console wiring, offline (BigQuery, the model and
Layer 2 are stubbed; the decision logic itself is the real performance.py).

  - evaluate_performance: windows by week, WAIT / HOLD / RETRAIN, a missing cutoff or any error is ATTENTION and never a retrain,
    the demo simulation works on a copy, retraining always reads the real data
  - gate1 and preview: the decision, the evidence, repeated previews give the same answer
  - a run: step order, only RETRAIN retrains, ATTENTION ends as 'attention', the audit log keeps the evidence, a paused run
    re-checks its evidence and never retrains on stale evidence, a manual abort retrains nothing
  - demo options, the simulation scenario and Reset; the console routes and rules; consent still never touches Layer 1

Run:  python3 -I test_trainer_decision.py"""
from __future__ import annotations

import contextlib
import copy
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

sys.path.insert(0, ".")
import numpy as np
import pandas as pd
import common
import consent
import console
import data_dates
import demo
import layer2
import performance
import workflow
from test_consent import World as ConsentWorld
from test_performance_trigger import CUTOFF, call_uplift, make_perf, outcome_frame, week_list

PASSES, FAILS = 0, []
PRE = ["2026-06-22", CUTOFF]
VERSION = "v3-thru-2026-06-29"


def returns(value: Any) -> Callable[..., Any]:
    """A stub that ignores its arguments and returns (a copy of) `value`."""
    def stub(*args: Any, **kwargs: Any) -> Any:
        return copy.deepcopy(value)
    return stub


def check(name: str, cond: Any, detail: Any = "") -> None:
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


@contextlib.contextmanager
def patched(*pairs: tuple[Any, dict[str, Any]]) -> Iterator[None]:
    """Set attributes on modules/objects for the duration of the block, then put them back."""
    saved = [(obj, {k: getattr(obj, k) for k in attrs}) for obj, attrs in pairs]
    for obj, attrs in pairs:
        for k, v in attrs.items():
            setattr(obj, k, v)
    try:
        yield
    finally:
        for obj, old in saved:
            for k, v in old.items():
                setattr(obj, k, v)


def state(cutoff: Optional[str] = CUTOFF, latest: str = "2026-07-27", version: Optional[str] = VERSION, new_weeks: int = 4) -> dict:
    return {"latest_outcome_week": latest, "outcome_weeks_total": 30, "layer1_model_version": version, "model_cutoff": cutoff,
            "new_outcome_weeks": new_weeks}


def frame(n_post: int, effect: Any = 0.0, rows_per_week: int = 400) -> pd.DataFrame:
    return outcome_frame(PRE + week_list(n_post), rows_per_week, effect)


def attention_perf(error: str = "bq down") -> dict:
    return performance.decide([], CUTOFF, error=error, latest_outcome_week="2026-07-27")


class ModelStub:
    """Stands in for the T-learner: records what it was trained on and predicts a constant uplift of 1.0 for 'call'."""
    def __init__(self, fail: Optional[Exception] = None) -> None:
        self.fail, self.fits = fail, []

    def fit(self, train: pd.DataFrame) -> tuple[dict, str]:
        if self.fail:
            raise self.fail
        self.fits.append(train)
        return {"rows": len(train)}, "enc"

    def predict(self, models: dict, enc: str, df: pd.DataFrame) -> pd.DataFrame:
        return call_uplift(df)

    def consent(self, hcp_ids: Any) -> np.ndarray:
        return np.ones(len(hcp_ids), dtype=int)

    def patches(self) -> tuple[Any, dict[str, Any]]:
        return workflow.base, {"fit_tlearner": self.fit, "predict_uplift": self.predict, "live_consent": self.consent}


def evaluate(df: pd.DataFrame, st: dict, simulation: Optional[str] = None, model: Optional[ModelStub] = None) -> tuple[dict, ModelStub]:
    model = model or ModelStub()

    def scenario() -> Optional[str]:
        return simulation
    with patched(model.patches(), (workflow, {"active_simulation": scenario})):
        return workflow.evaluate_performance(st, df), model


def evidence_of(facts: dict) -> dict:
    """The evidence dict inside a step's facts (flattened, or nested under 'performance')."""
    return facts if "windows" in facts else facts.get("performance", {})


# ------------------------------------------------------------------------------------------------ evaluate_performance
def test_evaluate_performance() -> None:
    d, m = evaluate(frame(4), state())
    wins = d["windows"]
    check("four failing weeks after the cutoff: RETRAIN on two distinct windows",
          d["decision"] == "RETRAIN" and [(w["window_start"], w["window_end"]) for w in wins] == [(week_list(4)[0], week_list(4)[1]), (week_list(4)[2], week_list(4)[3])], d["decision"])
    check("the evidence is unrounded and complete", all(w["status"] == "eligible" and w["n_rows"] == 800 and w["predicted_uplift"] == 1.0
                                                          and w["realized_uplift"] == 0.0 and w["breach"] is True and w["realized_ci95"] for w in wins), wins)
    check("it echoes the cutoff, latest week, threshold, caveat and no simulation",
          d["cutoff"] == CUTOFF and d["latest_outcome_week"] == "2026-07-27" and d["threshold"] == performance.THRESHOLD
          and d["caveat"] == performance.CAVEAT and d["simulated"] is None and d["error"] is None)
    check("the model is trained once, only through the cutoff",
          len(m.fits) == 1 and set(m.fits[0].week) == set(PRE) and m.fits[0].week.max() <= CUTOFF, [sorted(set(f.week)) for f in m.fits])
    check("two distinct windows, so the first alone only holds", evaluate(frame(2), state())[0]["decision"] == "HOLD")
    check("healthy outcomes: HOLD", evaluate(frame(4, 1.0), state())[0]["decision"] == "HOLD")

    one, m1 = evaluate(frame(1), state(latest="2026-07-06"))
    check("one new week: WAIT, and no model is fitted", one["decision"] == "WAIT" and m1.fits == [], one["decision"])
    three, _ = evaluate(frame(3), state(latest="2026-07-20"))
    check("a third week is a partial window: reported, not judged", three["partial_weeks"] == week_list(3)[2:] and len(three["windows"]) == 1
          and three["decision"] == "HOLD", three)
    six, _ = evaluate(frame(6, {**{w: 0.0 for w in PRE}, **{w: (0.0 if i < 2 or i >= 4 else 1.0) for i, w in enumerate(week_list(6))}}), state(latest=week_list(6)[-1]))
    check("a recovery in between resets the sequence: breach, recovery, breach is only a HOLD",
          six["decision"] == "HOLD" and six["consecutive_breaches"] == 1 and [w["breach"] for w in six["windows"]] == [True, False, True], six["decision"])
    thin, _ = evaluate(frame(4, rows_per_week=100), state())
    check("windows under 500 rows are insufficient: WAIT", thin["decision"] == "WAIT" and all(w["status"] == "insufficient" for w in thin["windows"]), thin["decision"])

    # ATTENTION never falls through to a retrain
    boom, mb = evaluate(frame(4), state(), model=ModelStub(fail=RuntimeError("model blew up")))
    check("a failing model is ATTENTION with the error, not a retrain", boom["decision"] == "ATTENTION" and "model blew up" in (boom["error"] or ""), boom)
    long, _ = evaluate(frame(4), state(), model=ModelStub(fail=RuntimeError("x" * 1000)))
    check("the error text is truncated", long["decision"] == "ATTENTION" and len(long["error"]) <= 300)
    nocut, _ = evaluate(frame(4), state(cutoff=None))
    check("a missing cutoff is ATTENTION", nocut["decision"] == "ATTENTION")

    touched: list[str] = []

    def bq_forbidden(sql: str) -> Any:
        touched.append(sql)
        raise AssertionError("BigQuery must not be touched")
    model = ModelStub()
    with patched((common, {"bq_query": bq_forbidden, "bq_df": bq_forbidden}), model.patches()):
        d0 = workflow.evaluate_performance(state(cutoff=None))
    check("a missing cutoff is ATTENTION without touching BigQuery or fitting", d0["decision"] == "ATTENTION" and touched == [] and model.fits == [], touched)

    def bq_down(sql: str) -> Any:
        raise RuntimeError("bigquery is down")
    with patched((common, {"bq_df": bq_down}), (workflow, {"active_simulation": returns(None)})):
        down = workflow.evaluate_performance(state())
    check("BigQuery failing while reading outcomes is ATTENTION", down["decision"] == "ATTENTION" and "bigquery is down" in down["error"], down)

    # the query, when no frame is injected
    sqls: list[str] = []

    def bq_df(sql: str) -> pd.DataFrame:
        sqls.append(sql)
        return frame(4)
    model = ModelStub()
    with patched((common, {"bq_df": bq_df}), model.patches(), (workflow, {"active_simulation": returns(None)})):
        read = workflow.evaluate_performance(state())
    check("it reads randomized rows whose outcome has arrived",
          read["decision"] == "RETRAIN" and len(sqls) == 1 and "FROM nba.uplift_train WHERE is_randomized" in sqls[0]
          and workflow.base.OUTCOME_KNOWN in sqls[0], sqls)

    # the demo simulation: an in-memory copy, labelled, and the source stays as it is
    src = frame(4, 1.0)
    before = src.copy(deep=True)
    real, _ = evaluate(src, state())
    sim, ms = evaluate(src, state(), simulation="degraded")
    check("without a simulation the healthy outcomes HOLD and nothing is labelled simulated", real["decision"] == "HOLD" and real["simulated"] is None)
    check("a degraded simulation turns the same outcomes into RETRAIN", sim["decision"] == "RETRAIN" and all(w["breach"] for w in sim["windows"]), sim["decision"])
    check("the result says it is simulated, which scenario, and that a retrain uses real data",
          sim["simulated"]["scenario"] == "degraded" and sim["simulated"]["label"]
          and "simulated" in sim["simulated"]["note"].lower() and "real" in sim["simulated"]["note"].lower(), sim["simulated"])
    check("the injected outcomes are never changed", src.equals(before))
    check("the model is still trained on the real pre-cutoff rows", ms.fits[0].reset_index(drop=True).equals(src[src.week <= CUTOFF].reset_index(drop=True)))
    check("the simulation changes the evidence id", sim["evidence_id"] != real["evidence_id"])
    weak = frame(4, 0.3)
    check("a healthy simulation lifts weak outcomes out of breach (and without it they breach)",
          evaluate(weak, state())[0]["decision"] == "RETRAIN" and evaluate(weak, state(), simulation="healthy")[0]["decision"] == "HOLD")

    # through the real active_simulation reader
    def bq_sim(sql: str) -> list[dict]:
        return [{"detail": json.dumps({"scenario": "degraded"})}] if "simulation" in sql else []
    with patched((common, {"bq_query": bq_sim}), ModelStub().patches()):
        via = workflow.evaluate_performance(state(), src)
    check("an active simulation in nba.demo_changes is applied", via["decision"] == "RETRAIN" and via["simulated"]["scenario"] == "degraded", via["decision"])


def test_active_simulation() -> None:
    def reading(rows: Any) -> Optional[str]:
        sqls: list[str] = []

        def bq(sql: str) -> Any:
            sqls.append(sql)
            if isinstance(rows, Exception):
                raise rows
            return rows
        with patched((common, {"bq_query": bq})):
            got = workflow.active_simulation()
        reading.sqls = sqls
        return got
    reading.sqls = []
    check("the latest unreverted simulation is returned", reading([{"detail": '{"scenario": "healthy"}'}]) == "healthy")
    check("it reads the unreverted 'simulation' rows of demo_changes", all(s in reading.sqls[0] for s in ("demo_changes", "simulation")), reading.sqls)
    check("an unknown scenario is no simulation", reading([{"detail": '{"scenario": "optimistic"}'}]) is None)
    check("no rows is no simulation", reading([]) is None)
    check("malformed detail is no simulation", reading([{"detail": "not json"}]) is None)
    check("a query failure is no simulation, and never raises", reading(RuntimeError("down")) is None)


def test_retrain_uses_real_data() -> None:
    sqls, written, asked = [], [], []
    real = frame(4, 1.0)

    def bq_df(sql: str) -> pd.DataFrame:
        sqls.append(sql)
        return real.copy()

    def score(df: pd.DataFrame, version: str, write_files: bool = False) -> pd.DataFrame:
        written.append((df, version, write_files))
        return pd.DataFrame({"recommended_channel": ["call", "email", "call"]})

    def scenario() -> str:
        asked.append(1)
        return "degraded"
    with patched((common, {"bq_df": bq_df}), (workflow.base, {"score_and_write": score}), (workflow, {"active_simulation": scenario})):
        r = workflow.retrain("2026-07-27", "v4-thru-2026-07-27")
    check("retrain reads randomized, known-outcome rows through the week",
          "FROM nba.uplift_train WHERE is_randomized" in sqls[0] and workflow.base.OUTCOME_KNOWN in sqls[0] and "week <= '2026-07-27'" in sqls[0], sqls)
    check("retrain never consults the simulation and trains on the real rows", asked == [] and written[0][0].equals(real) and written[0][1:] == ("v4-thru-2026-07-27", False))
    check("retrain reports what it did", r["model_version"] == "v4-thru-2026-07-27" and r["trained_through"] == "2026-07-27" and r["train_rows"] == len(real)
          and r["layer1_mix"] == {"call": 2, "email": 1}, r)


# ------------------------------------------------------------------------------------------------ gate1 and preview
def test_gate1() -> None:
    check("the two-week rule and the old drift check are gone", not hasattr(workflow, "MIN_NEW_WEEKS") and not hasattr(workflow, "drift_check"))
    check("the data-dates page no longer states a two-week rule", not hasattr(data_dates, "RETRAIN_AFTER_WEEKS"))
    for kinds, want in (("BB", "RETRAIN"), ("BO", "HOLD"), ("", "WAIT")):
        perf = make_perf(kinds, latest="2026-07-27")
        g = workflow.gate1(state(), perf)
        check(f"gate1 follows the performance decision ({want})", g["decision"] == want == perf["decision"], g["decision"])
        check(f"gate1 ({want}) keeps the evidence", g["performance"] == perf)
        check(f"gate1 ({want}): a next version only for RETRAIN", g["next_version"] == ("v4-thru-2026-07-27" if want == "RETRAIN" else None), g["next_version"])
        check(f"gate1 ({want}) gives a reason", isinstance(g["reason"], str) and g["reason"])
    for kinds in ("BB", "BO"):
        check(f"gate1 ({kinds}) says the threshold is provisional", "provisional" in workflow.gate1(state(), make_perf(kinds))["reason"].lower())
    att = workflow.gate1(state(), attention_perf())
    check("gate1 ATTENTION: no retrain, no next version", att["decision"] == "ATTENTION" and att["next_version"] is None, att)
    check("the number of new weeks no longer decides: 0 weeks with a RETRAIN, 9 weeks with a HOLD",
          workflow.gate1(state(new_weeks=0), make_perf("BB"))["decision"] == "RETRAIN"
          and workflow.gate1(state(new_weeks=9), make_perf("BO"))["decision"] == "HOLD")
    check("the next version number follows the current model", workflow.gate1(state(version="v7-thru-2026-06-29"), make_perf("BB"))["next_version"] == "v8-thru-2026-07-27")


class PreviewWorld:
    """Stubs what preview() touches around the real evaluate_performance and gate1."""
    def __init__(self, df: pd.DataFrame, log_error: Optional[Exception] = None, model: Optional[ModelStub] = None) -> None:
        self.df, self.log_error, self.model = df, log_error, model or ModelStub()
        self.refreshes, self.audit, self.retrains = 0, [], []

    def refresh(self) -> dict:
        self.refreshes += 1
        return {"statements_run": 0}

    def log_run(self, run_id: str, agent: str, step: str, decision: str, rationale: str = "", inputs: str = "", outputs: str = "", status: str = "ok") -> None:
        if self.log_error:
            raise self.log_error
        self.audit.append({"step": step, "decision": decision, "outputs": outputs})

    def gate2(self) -> tuple[pd.DataFrame, dict, dict]:
        return pd.DataFrame(), {}, {"decision": "SKIP", "reason": "Layer 2 matches the published table."}

    def bq_df(self, sql: str) -> pd.DataFrame:
        return self.df.copy()

    def retrain(self, *args: Any) -> None:
        self.retrains.append(args)

    def __enter__(self) -> "PreviewWorld":
        self._cm = patched((workflow, {"refresh_features": self.refresh, "get_state": returns(state()), "gate2": self.gate2,
                                       "active_simulation": returns(None), "retrain": self.retrain}),
                           (common, {"bq_df": self.bq_df, "log_run": self.log_run}), self.model.patches())
        self._cm.__enter__()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._cm.__exit__(*exc)


def test_preview() -> None:
    with PreviewWorld(frame(4)) as w:
        p1, p2 = workflow.preview(), workflow.preview()
    check("preview returns the state, the performance, both gates", set(p1) == {"state", "performance", "gate1", "gate2"}, sorted(p1))
    check("gate1 carries the same evidence", p1["gate1"]["performance"] == p1["performance"] and p1["gate1"]["decision"] == p1["performance"]["decision"] == "RETRAIN")
    check("the preview shows the windows", [x["status"] for x in p1["performance"]["windows"]] == ["eligible", "eligible"])
    check("RETRAIN makes gate 2 RUN", p1["gate2"]["decision"] == "RUN", p1["gate2"])
    check("repeated previews give identical evidence and decisions, with no extra breach",
          p1["performance"] == p2["performance"] and p1["gate1"]["decision"] == p2["gate1"]["decision"]
          and p1["performance"]["evidence_id"] == p2["performance"]["evidence_id"] and len(p2["performance"]["windows"]) == 2)
    check("preview retrains nothing and refreshes features each time", w.retrains == [] and w.refreshes == 2)
    rows = [a for a in w.audit if a["step"] == "preview_gate1"]
    check("each preview logs its evidence and decision to the audit log",
          len(rows) == 2 and all(r["decision"] == "RETRAIN" and p1["performance"]["evidence_id"] in r["outputs"] for r in rows), w.audit)

    with PreviewWorld(frame(4, 1.0)) as w:
        hold = workflow.preview()
    check("a healthy model: HOLD, and gate 2 keeps its own answer", hold["gate1"]["decision"] == "HOLD" and hold["gate2"]["decision"] == "SKIP", hold["gate1"]["decision"])
    with PreviewWorld(frame(1), model=ModelStub()) as w:
        wait = workflow.preview()
    check("too few weeks: WAIT", wait["gate1"]["decision"] == "WAIT" and wait["performance"]["windows"] == [])
    with PreviewWorld(frame(4), model=ModelStub(fail=RuntimeError("no model"))) as w:
        att = workflow.preview()
    check("an evaluation failure previews as ATTENTION and plans no retrain", att["gate1"]["decision"] == "ATTENTION" and att["gate2"]["decision"] == "SKIP" and w.retrains == [])
    with PreviewWorld(frame(4), log_error=RuntimeError("audit down")) as w:
        ok = workflow.preview()
    check("a failing audit log never breaks the preview", ok["gate1"]["decision"] == "RETRAIN")


# ------------------------------------------------------------------------------------------------ runs
class Flow:
    """Everything a run touches, stubbed and recorded. `perfs` are returned by successive evaluate_performance calls (the last repeats);
    None leaves the real evaluator in place (give it a model and data through `extra`)."""
    def __init__(self, perfs: Optional[list[dict]], st: Optional[dict] = None) -> None:
        self.perfs, self.st = (list(perfs) if perfs else None), st or state()
        self.eval_states: list[dict] = []
        self.retrains: list[tuple] = []
        self.audit: list[dict] = []

    def evaluate(self, st: dict, df: Optional[pd.DataFrame] = None) -> dict:
        self.eval_states.append(dict(st))
        return self.perfs.pop(0) if len(self.perfs) > 1 else self.perfs[0]

    def get_state(self) -> dict:
        return dict(self.st)

    def retrain(self, through: str, version: str) -> dict:
        self.retrains.append((through, version))
        return {"model_version": version, "trained_through": through, "train_rows": 10, "layer1_mix": {"call": 1}}

    def log_run(self, run_id: str, agent: str, step: str, decision: str, rationale: str = "", inputs: str = "", outputs: str = "", status: str = "ok") -> None:
        self.audit.append({"step": step, "decision": decision, "rationale": rationale, "outputs": outputs, "status": status})

    def patches(self) -> list[tuple[Any, dict[str, Any]]]:
        wf = {"snapshot": returns({"contacts": 1}), "refresh_features": returns({"statements_run": 0}),
              "get_state": self.get_state, "retrain": self.retrain,
              "gate2": returns((pd.DataFrame(), {}, {"decision": "SKIP", "reason": "Layer 2 matches the published table."})),
              "verify": returns({"status": "PASS", "checks": [{"name": "c", "ok": True, "detail": "d"}], "published": {}}),
              "final_report": returns("report")}
        if self.perfs is not None:
            wf["evaluate_performance"] = self.evaluate
        return [(workflow, wf), (common, {"log_run": self.log_run})]

    def step(self, step_id: str) -> list[dict]:
        return [a for a in self.audit if a["step"] == step_id]

    def facts(self, step_id: str) -> dict:
        return json.loads(self.step(step_id)[-1]["outputs"])["facts"]


def step_ids(run: workflow.Run) -> list[str]:
    return [s["id"] for s in run.steps]


def run_auto(flow: Flow, *extra: tuple[Any, dict[str, Any]]) -> workflow.Run:
    run = workflow.Run("auto", narrate_on=False)
    with patched(*flow.patches(), *extra):
        workflow.execute(run)
    return run


def run_stepper(flow: Flow, actions: list[str], on_pause: Optional[Callable[[str], None]] = None, timeout: float = 20.0) -> workflow.Run:
    """Run in stepper mode on a thread and answer each pause with the next action (default 'continue')."""
    run = workflow.Run("stepper", narrate_on=False)
    with patched(*flow.patches()):
        t = threading.Thread(target=workflow.execute, args=(run,), daemon=True)
        t.start()
        seen, deadline = None, time.time() + timeout
        while t.is_alive() and time.time() < deadline:
            w = run.waiting
            if w is not None and w is not seen:
                seen = w
                if on_pause:
                    on_pause(w["key"])
                run.control(actions.pop(0) if actions else "continue")
            time.sleep(0.01)
        t.join(1)
        check("the stepper run finished (no hang)", not t.is_alive())
    return run


RETRAIN_STEPS = ["refresh", "layer1_eval", "freshness", "layer1_retrain", "layer2_gate", "layer2", "verify", "report"]
SKIP_STEPS = ["refresh", "layer1_eval", "freshness", "layer1", "layer2_gate", "layer2", "verify", "report"]


def test_run_auto() -> None:
    flow = Flow([make_perf("BB", latest="2026-07-27")])
    run = run_auto(flow)
    check("RETRAIN: the evaluation runs before Gate 1, then Layer 1 retrains, then Layer 2", step_ids(run) == RETRAIN_STEPS, step_ids(run))
    check("RETRAIN retrains once, through the latest week, as the next version", flow.retrains == [("2026-07-27", "v4-thru-2026-07-27")], flow.retrains)
    check("an auto run evaluates once and does not re-check", len(flow.eval_states) == 1 and "gate1_recheck" not in step_ids(run))
    check("the run finishes done", run.status == "done", (run.status, run.error))
    check("the run view carries the evidence", run.view()["performance"]["decision"] == "RETRAIN" and len(run.view()["performance"]["windows"]) == 2)
    check("a fresh run has no evidence yet", workflow.Run("auto", narrate_on=False).view()["performance"] is None)
    check("the run view is JSON-serializable", bool(json.dumps(run.view(), default=str)))

    for kinds, label in (("BO", "HOLD"), ("", "WAIT")):
        flow = Flow([make_perf(kinds, latest="2026-07-27")])
        run = run_auto(flow)
        check(f"{label}: Layer 1 is skipped and nothing is retrained", step_ids(run) == SKIP_STEPS and flow.retrains == [] and run.status == "done", step_ids(run))
        check(f"{label}: the skipped Layer 1 step says why", [s for s in run.steps if s["id"] == "layer1"][0]["status"] == "skipped")

    flow = Flow([attention_perf("bq down")])
    run = run_auto(flow)
    check("ATTENTION: no retrain, the run still checks Layer 2", step_ids(run) == SKIP_STEPS and flow.retrains == [], step_ids(run))
    check("ATTENTION: the run ends as 'attention'", run.status == "attention", run.status)

    # the audit log keeps the evidence
    perf = make_perf("BB", latest="2026-07-27", breach_realized=0.123456789012)
    flow = Flow([perf])
    run_auto(flow)
    for sid in ("layer1_eval", "freshness"):
        rows = flow.step(sid)
        ev = evidence_of(flow.facts(sid)) if rows else {}
        check(f"audit: {sid} is logged with the full evidence", len(rows) == 1 and len(ev.get("windows", [])) == 2
              and {"threshold", "caveat", "simulated", "reason"} <= set(ev), (sid, sorted(ev)))
        check(f"audit: {sid} keeps the unrounded realized uplift", rows and "0.123456789012" in rows[0]["outputs"] and ev["windows"][0]["realized_uplift"] == 0.123456789012)
        check(f"audit: {sid} records the decision", rows and "RETRAIN" in json.dumps(flow.facts(sid)) + rows[0]["decision"] + rows[0]["rationale"])
    check("audit: the freshness step logs the decision", flow.facts("freshness").get("decision") == "RETRAIN")

    flow = Flow([make_perf("BB", latest="2026-07-27")], st=state(new_weeks=0))
    run_auto(flow)
    check("a run is driven by the windows, not by the new-week count", flow.retrains == [("2026-07-27", "v4-thru-2026-07-27")])

    # an evaluation failure is ATTENTION end to end (the real evaluator, data that WOULD retrain)
    flow = Flow(None)
    with patched((common, {"bq_df": returns(frame(4))}), (workflow, {"active_simulation": returns(None)})):
        run = run_auto(flow, ModelStub(fail=RuntimeError("fit failed")).patches())
    check("an evaluation failure never falls through to a retrain", flow.retrains == [] and run.performance["decision"] == "ATTENTION" and run.status == "attention",
          (flow.retrains, run.status))
    check("...and the failure is in the audit log", "fit failed" in flow.step("layer1_eval")[0]["outputs"])
    flow = Flow(None)
    with patched((common, {"bq_df": returns(frame(4))}), (workflow, {"active_simulation": returns(None)})):
        run = run_auto(flow, ModelStub().patches())
    check("the real evaluator end to end: failing windows retrain", flow.retrains == [("2026-07-27", "v4-thru-2026-07-27")] and run.status == "done", (flow.retrains, run.status))
    check("...and the run's steps and decision match", step_ids(run) == RETRAIN_STEPS and run.performance["decision"] == "RETRAIN")


def test_run_stepper() -> None:
    perf = make_perf("BB", latest="2026-07-27")
    # unchanged evidence: re-checked, then retrained
    flow = Flow([perf, make_perf("BB", latest="2026-07-27")])
    run = run_stepper(flow, [])
    check("paused RETRAIN with unchanged evidence: re-check, then retrain",
          step_ids(run) == ["refresh", "layer1_eval", "freshness", "gate1_recheck", "layer1_retrain", "layer2_gate", "layer2", "verify", "report"]
          and flow.retrains == [("2026-07-27", "v4-thru-2026-07-27")], step_ids(run))
    check("...the evidence was recomputed from a fresh state", len(flow.eval_states) == 2 and run.status == "done", (len(flow.eval_states), run.status))

    # the evidence changed while paused: a different decision
    flow = Flow([perf, make_perf("BO", latest="2026-07-27")])
    run = run_stepper(flow, [])
    recheck = [s for s in run.steps if s["id"] == "gate1_recheck"][0]
    check("evidence changed while paused (now HOLD): no stale retrain, and the run goes on to Layer 2",
          flow.retrains == [] and "layer1_retrain" not in step_ids(run) and "layer2_gate" in step_ids(run) and run.status == "done", step_ids(run))
    check("...the new decision and the change are reported",
          "HOLD" in json.dumps(recheck, default=str) and "changed" in recheck["reason"].lower(), recheck["reason"])
    check("...the run shows the new evidence", run.view()["performance"]["decision"] == "HOLD")
    check("...and Layer 1 is recorded as skipped", [s for s in run.steps if s["id"] == "layer1"][0]["status"] == "skipped")

    # the decision is still RETRAIN but the evidence is different
    third = make_perf("BBB", latest="2026-07-27")
    flow = Flow([perf, third])
    run = run_stepper(flow, [])
    check("still RETRAIN but on different evidence: not retrained on stale evidence", third["decision"] == "RETRAIN" and third["evidence_id"] != perf["evidence_id"]
          and flow.retrains == [], flow.retrains)

    # the model changed while paused
    new_state = state(cutoff="2026-07-13", version="v0-thru-2026-07-13", new_weeks=2)
    other = make_perf("BB", cutoff="2026-07-13", latest="2026-07-27")
    flow = Flow([perf, other])

    def swap(key: str) -> None:
        if key == "gate1":
            flow.st = new_state
    run = run_stepper(flow, [], on_pause=swap)
    check("the re-check reads the current state, so a changed model is caught",
          len(flow.eval_states) == 2 and flow.eval_states[0]["model_cutoff"] == CUTOFF and flow.eval_states[1]["model_cutoff"] == "2026-07-13" and flow.retrains == [], flow.eval_states)

    # the re-check turns up an evaluation failure
    flow = Flow([perf, attention_perf("went down while paused")])
    run = run_stepper(flow, [])
    check("a failed re-check is ATTENTION: no retrain, and the run ends as 'attention'", flow.retrains == [] and run.status == "attention", (flow.retrains, run.status))

    # abort at the pause
    flow = Flow([perf])
    run = run_stepper(flow, ["abort"])
    check("abort at Gate 1: nothing is retrained and the run is aborted", run.status == "aborted" and flow.retrains == [], (run.status, flow.retrains))
    check("abort at Gate 1 stops right after the gate, with no re-check", step_ids(run) == ["refresh", "layer1_eval", "freshness"] and len(flow.eval_states) == 1, step_ids(run))
    flow = Flow([perf])
    run = run_stepper(flow, ["continue", "abort"])
    check("abort at Gate 2 after a retrain: the run is aborted", run.status == "aborted" and len(flow.retrains) == 1, (run.status, flow.retrains))

    # the other decisions pause and continue without a re-check
    for label, p in (("HOLD", make_perf("BO", latest="2026-07-27")), ("WAIT", make_perf("", latest="2026-07-27")), ("ATTENTION", attention_perf())):
        flow = Flow([p])
        run = run_stepper(flow, [])
        check(f"stepper {label}: no re-check, no retrain", step_ids(run) == SKIP_STEPS and flow.retrains == [] and len(flow.eval_states) == 1, step_ids(run))
        check(f"stepper {label}: the run ends {'attention' if label == 'ATTENTION' else 'done'}", run.status == ("attention" if label == "ATTENTION" else "done"), run.status)


# ------------------------------------------------------------------------------------------------ demo
def test_demo() -> None:
    weeks = week_list(12)

    def bq(sql: str) -> list[dict]:
        return [{"w": w} for w in weeks] if "DISTINCT CAST(week" in sql else []
    with patched((demo, {"ensure_tables": returns(None)}), (demo.common, {"bq_query": bq})):
        opts = demo.options()
    check("the three options are offered", {"consent", "rewind", "simulate"} <= set(opts), sorted(opts))
    choices = opts["rewind"]["choices"]
    check("rewind choices carry the cutoff, the unseen weeks and the number of full windows, and no gate1 prediction",
          [set(c) for c in choices] == [{"weeks_back", "model_cutoff", "new_outcome_weeks", "full_windows"}] * 4
          and [(c["weeks_back"], c["new_outcome_weeks"], c["full_windows"]) for c in choices] == [(1, 1, 0), (2, 2, 1), (4, 4, 2), (8, 8, 4)]
          and all(c["model_cutoff"] == weeks[-1 - c["weeks_back"]] for c in choices), choices)
    text = opts["rewind"]["expect"].lower()
    check("the rewind text says the decision depends on measured performance, not on a number of weeks",
          "performance" in text and "4" in text and "2 or more weeks" not in text and "hold when only 1" not in text, opts["rewind"]["expect"])
    sim = opts["simulate"]
    prose = " ".join(str(v) for k, v in sim.items() if k != "choices").lower()
    check("the simulate option is numbered III and marked demo only", sim["title"].startswith("III.") and "demo only" in sim["title"].lower(), sim["title"])
    check("one choice per scenario", [(c["scenario"], c["label"]) for c in sim["choices"]] == [(k, v["label"]) for k, v in performance.SCENARIOS.items()], sim["choices"])
    check("it says outcomes are changed in memory only, source outcomes are never written, and a retrain uses the real data",
          "memory" in prose and "never" in prose and "real" in prose and "simulated" in prose, prose)
    check("the consent option is unchanged in shape", {"title", "what", "expect", "candidates"} <= set(opts["consent"]))

    # simulate_performance
    events: list[tuple] = []

    def ensure() -> None:
        events.append(("ensure",))

    def bq_log(sql: str) -> list:
        events.append(("sql", sql))
        return []

    def log_change(option: str, hcp: str, detail: dict) -> str:
        events.append(("log", option, hcp, detail))
        return "chgS"
    with patched((demo, {"ensure_tables": ensure, "_log_change": log_change}), (demo.common, {"bq_query": bq_log})):
        r = demo.simulate_performance("degraded")
    check("simulate_performance logs the scenario so Reset can undo it", ("log", "simulation", "-", {"scenario": "degraded"}) in events, events)
    check("it returns the option, the scenario and a summary", r["option"] == "simulate" and r["scenario"] == "degraded" and "simulat" in r["summary"].lower(), r)
    check("it creates the bookkeeping table first", events[0] == ("ensure",), events)
    revert = [i for i, e in enumerate(events) if e[0] == "sql" and "SET reverted = TRUE" in e[1] and "simulation" in e[1]]
    logged = [i for i, e in enumerate(events) if e[0] == "log"]
    check("an earlier simulation is superseded (reverted) before the new one is logged", revert and revert[0] < logged[0], events)
    check("it writes nothing to the outcomes", not any(e[0] == "sql" and any(t in e[1] for t in ("uplift_train", "raw_touch_log")) for e in events), events)
    events.clear()
    with patched((demo, {"ensure_tables": ensure, "_log_change": log_change}), (demo.common, {"bq_query": bq_log})):
        bad = None
        try:
            demo.simulate_performance("optimistic")
        except ValueError as e:
            bad = str(e)
    check("an unknown scenario is refused before anything is written", bad and not any(e[0] in ("log", "sql") for e in events), (bad, events))

    # Reset clears an active simulation
    for active in (True, False):
        sqls: list[str] = []

        def bq_reset(sql: str) -> list[dict]:
            sqls.append(sql)
            if sql.startswith("SELECT") and "option = 'simulation'" in sql:
                return [{"change_id": "s1", "hcp_id": "-", "detail": '{"scenario": "degraded"}'}] if active else []
            return []
        with patched((demo, {"ensure_tables": returns(None)}), (demo.common, {"bq_query": bq_reset}),
                     (workflow, {"get_state": returns({"layer1_model_version": workflow.BASELINE_VERSION})}),
                     (layer2, {"compute": returns((pd.DataFrame(), {})), "publish": returns(None)})):
            res = demo.reset()
        said = " ".join(res["steps"]).lower()
        check(f"Reset {'reports clearing' if active else 'is quiet about'} a simulation", ("simulat" in said) == active, res["steps"])
        check("Reset marks every change reverted", any("SET reverted = TRUE" in s and "option" not in s for s in sqls), sqls)


# ------------------------------------------------------------------------------------------------ console
def wait_for(task_id: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    while console.TASKS[task_id]["status"] == "running" and time.time() < deadline:
        time.sleep(0.01)
    return console.TASKS[task_id]


def test_console() -> None:
    calls: list[tuple] = []

    def simulate(scenario: str) -> dict:
        calls.append(("simulate", scenario))
        return {"summary": "ok"}

    def withdraw(hcp: str, say: Any = None) -> dict:
        calls.append(("consent", hcp))
        return {"summary": "ok"}

    def rewind(weeks_back: int) -> dict:
        calls.append(("rewind", weeks_back))
        return {"summary": "ok"}
    console.TASKS.clear()
    with patched((console.demo, {"simulate_performance": simulate, "inject_consent_withdrawal": withdraw, "rewind_model": rewind})):
        for scenario in performance.SCENARIOS:
            code, body = console.api_inject({"option": "simulate", "scenario": scenario})
            task = wait_for(body["task"]) if code == 202 else {}
            check(f"inject simulate '{scenario}' starts a task and runs it", code == 202 and task.get("status") == "done" and ("simulate", scenario) in calls, (code, body, task))
        n = len(calls)
        for bad in ({"option": "simulate", "scenario": "optimistic"}, {"option": "simulate"}, {"option": "simulate", "scenario": None}):
            code, body = console.api_inject(bad)
            check(f"inject simulate with {bad.get('scenario', 'no scenario')!r} is a 400", code == 400 and "error" in body, (code, body))
        check("a refused simulation runs nothing", len(calls) == n and all(t["status"] != "running" for t in console.TASKS.values()), calls[n:])
        console.TASKS["busy"] = {"id": "busy", "kind": "rewind the model", "status": "running", "step": None, "summary": None, "error": None, "t0": time.time()}
        code, body = console.api_inject({"option": "simulate", "scenario": "degraded"})
        check("a simulation is refused while another task runs (409), like the other options", code == 409 and len(calls) == n, (code, body))
        console.TASKS.clear()
        code, body = console.api_inject({"option": "consent", "hcp_id": "H100000"})
        wait_for(body["task"])
        code2, body2 = console.api_inject({"option": "rewind", "weeks_back": 4})
        wait_for(body2["task"])
        check("consent and rewind still work", code == 202 and code2 == 202 and ("consent", "H100000") in calls and ("rewind", 4) in calls, calls)
        check("an unknown option is still a 400", console.api_inject({"option": "nope"})[0] == 400)
    console.TASKS.clear()

    saved_login = console.REQUIRE_LOGIN
    console.REQUIRE_LOGIN = False
    try:
        with patched((console.workflow, {"get_state": returns(state()), "snapshot": returns({"contacts": 1}),
                                         "recs_freshness": returns({"status": "current", "published_at": None, "source_changed_at": None})}),
                     (console.demo, {"active_changes": returns({"changes": []})})):
            st = console.api_state()
    finally:
        console.REQUIRE_LOGIN = saved_login
    check("the console reports the performance rule instead of a two-week rule",
          st["rules"] == {"window_weeks": 2, "min_window_rows": 500, "breach_ratio": 0.5, "required_windows": 2} and "min_new_weeks" not in st["rules"], st["rules"])


# ------------------------------------------------------------------------------------------------ consent
def test_consent_unchanged() -> None:
    called: list[str] = []

    def forbidden(name: str) -> Callable[..., Any]:
        def fn(*a: Any, **k: Any) -> Any:
            called.append(name)
            raise AssertionError(f"{name} must not run for a consent withdrawal")
        return fn
    with ConsentWorld() as w, patched((workflow, {n: forbidden(n) for n in ("retrain", "evaluate_performance", "gate1", "preview", "execute")}),
                                      (workflow.base, {"fit_tlearner": forbidden("fit_tlearner")})):
        res = consent.withdraw("H100000")
    check("a consent withdrawal never evaluates, retrains or fits Layer 1", called == [], called)
    check("Layer 1 is unchanged and Layer 2 is republished", res["layer1"]["hcps_changed"] == 0 and "Layer 1 (model) unchanged" in res["summary"]
          and "Layer 2 (rules) republished" in res["summary"], res["summary"])
    check("it still touches only the segments table", all("raw_hcp_segments" in e[1] for e in w.log if e[0] == "sql"))
    source = Path("consent.py").read_text()
    check("consent.py does not reference the workflow or the evaluation", not any(t in source for t in ("import workflow", "evaluate_performance", "fit_tlearner", "performance")))


def main() -> int:
    for t in (test_evaluate_performance, test_active_simulation, test_retrain_uses_real_data, test_gate1, test_preview, test_run_auto,
              test_run_stepper, test_demo, test_console, test_consent_unchanged):
        t()
    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
