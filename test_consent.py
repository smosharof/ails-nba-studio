"""consent.py: a withdrawal stops email through Layer 2 at once, never touching Layer 1. Offline (BigQuery stubbed).
Run:  python3 -I test_consent.py"""
import sys
sys.path.insert(0, ".")
import pandas as pd
import consent
import demo
import layer2
import workflow
from test_layer2_diff import frame
PASSES, FAILS = 0, []


def check(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValueError as e:
        return str(e)
    return None


class World:
    """Stubs BigQuery and Layer 2 around consent.withdraw, and records what happened, in order."""
    def __init__(self, consent_value=1, published=None, out=None, compute_error=None, publish_error=None, known=True):
        self.log, self.consent_value, self.known = [], consent_value, known
        self.published = published if published is not None else frame(3, final_channel="email", model_channel="email")
        self.out = out if out is not None else frame(3, final_channel="email", model_channel="email").assign(
            final_channel=["call", "email", "email"], blocked_reason=["email blocked: no email consent -> substituted call", None, None])
        self.compute_error, self.publish_error = compute_error, publish_error
        self._saved = (consent.common.bq_query, layer2.read_published, layer2.compute, layer2.publish)

    def __enter__(self):
        def bq(sql):
            self.log.append(("sql", sql))
            if sql.startswith("SELECT email_consent"):
                return [{"email_consent": self.consent_value}] if self.known else []
            return []
        consent.common.bq_query = bq
        layer2.read_published = lambda: (self.log.append(("read_published",)) or self.published)

        def compute(*a, **k):
            self.log.append(("compute",))
            if self.compute_error:
                raise self.compute_error
            return self.out, {"claim_source": "x"}

        def publish(out):
            self.log.append(("publish",))
            if self.publish_error:
                raise self.publish_error
        layer2.compute, layer2.publish = compute, publish
        return self

    def __exit__(self, *a):
        consent.common.bq_query, layer2.read_published, layer2.compute, layer2.publish = self._saved

    def steps(self):
        out = []
        for e in self.log:
            out.append(("update to %s" % e[1].split("email_consent = ")[1].split(" ")[0]) if e[0] == "sql" and e[1].startswith("UPDATE") else e[0] if e[0] != "sql" else "select")
        return out


def main():
    # ---- the happy path ---------------------------------------------------------------------------------
    with World() as w:
        res = consent.withdraw("H100000")
    check("it records the withdrawal, then recomputes Layer 2 and publishes, in that order",
          w.steps() == ["select", "read_published", "update to 0", "compute", "publish"], w.steps())
    check("it touches only the segments table: no training, no feature rebuild, no table creation",
          all("raw_hcp_segments" in e[1] for e in w.log if e[0] == "sql") and not hasattr(consent, "workflow") and not any(
              x in e[1] for e in w.log if e[0] == "sql" for x in ("uplift_train", "features", "CREATE", "recommendations ")))
    check("Layer 1 did not change", res["layer1"]["hcps_changed"] == 0 and res["layer1"]["total"] == 3 and res["layer1"]["model_version"] == "v2", res["layer1"])
    check("the model still prefers email for that HCP", res["layer1"]["model_channel"] == "email", res["layer1"])
    check("Layer 2 changed: the HCP goes from email to call, with the reason",
          res["layer2"]["before"] == "email" and res["layer2"]["after"] == "call" and "no email consent" in res["layer2"]["reason"], res["layer2"])
    check("Layer 2 counts the HCPs it changed", res["layer2"]["hcps_changed"] == 1 and res["layer2"]["total"] == 3, res["layer2"])
    check("it reports how long it took and says both layers in one line", res["seconds"] >= 0 and "Layer 1 (model) unchanged" in res["summary"] and "Layer 2 (rules) republished" in res["summary"], res["summary"])
    check("it returns the old consent so Reset can restore it", res["email_consent_before"] == 1)

    # ---- the withdrawal changes other HCPs through the budget: it says so ----------------------------------
    with World(out=frame(3, final_channel="email", model_channel="email").assign(final_channel=["call", "none (below budget)", "email"], contact_flag=[True, False, True])) as w:
        res = consent.withdraw("H100000")
    check("it counts every HCP whose channel or contact decision changed, not just the one withdrawn", res["layer2"]["hcps_changed"] == 2, res["layer2"])

    # ---- if recomputing or publishing fails, the consent value is put back ----------------------------------
    for label, kw in (("recomputing", {"compute_error": RuntimeError("bq down")}), ("publishing", {"publish_error": RuntimeError("load failed")})):
        with World(**kw) as w:
            try:
                consent.withdraw("H100000"); err = None
            except RuntimeError as e:
                err = str(e)
        check(f"a failure while {label} is raised, not hidden", err in ("bq down", "load failed"), err)
        check(f"a failure while {label} puts the consent back", w.steps()[-1] == "update to 1" and "update to 0" in w.steps(), w.steps())

    # ---- refusals write nothing --------------------------------------------------------------------------
    with World(consent_value=0) as w:
        msg = raises(consent.withdraw, "H100000")
    check("an HCP who already withdrew is refused, and nothing is recomputed or written", msg and "already has no email consent" in msg and w.steps() == ["select"], (msg, w.steps()))
    with World(known=False) as w:
        msg = raises(consent.withdraw, "H100000")
    check("an unknown HCP is refused", msg and "not in the HCP segment table" in msg and w.steps() == ["select"], (msg, w.steps()))
    with World() as w:
        msgs = [raises(consent.withdraw, x) for x in ("H1; DROP", "", None, "h100000")]
    check("a malformed id is refused before any SQL runs", all(m and "must look like" in m for m in msgs) and w.log == [], (msgs, w.log))
    with World() as w:
        a, b = raises(consent.set_consent, "H100000", 2), raises(consent.set_consent, "bad", 1)
    check("set_consent only takes 0 or 1 and a real-looking id", a and b and w.log == [], (a, b))

    # ---- the demo wrapper logs it so Reset can undo it ---------------------------------------------------------
    saved = (demo.ensure_tables, demo._log_change, consent.withdraw)
    logged = []
    demo.ensure_tables = lambda: None
    demo._log_change = lambda option, hcp, detail: logged.append((option, hcp, detail)) or "chg1"
    consent.withdraw = lambda h: {"hcp_id": h, "email_consent_before": 1, "summary": "s", "layer1": {}, "layer2": {}}
    try:
        r = demo.inject_consent_withdrawal("H100000")
    finally:
        demo.ensure_tables, demo._log_change, consent.withdraw = saved
    check("the Admin scenario goes through the real rule and logs the old value", logged == [("consent", "H100000", {"email_consent_before": 1})] and r["option"] == "consent" and r["change_id"] == "chg1" and r["hcp_id"] == "H100000", (logged, r))

    # ---- Reset restores consent and republishes Layer 2, without rebuilding features -------------------------------
    sqls, restored, calls = [], [], []
    saved = (demo.common.bq_query, demo.ensure_tables, consent.set_consent, workflow.get_state, workflow.refresh_features, workflow.retrain, layer2.compute, layer2.publish)
    demo.common.bq_query = lambda sql: (sqls.append(sql) or ([{"hcp_id": "H100000", "detail": '{"email_consent_before": 1}'}] if "option = 'consent'" in sql else []))
    demo.ensure_tables = lambda: None
    consent.set_consent = lambda h, v: restored.append((h, v))
    workflow.get_state = lambda: {"layer1_model_version": workflow.BASELINE_VERSION}
    workflow.refresh_features = lambda: calls.append("refresh_features")
    workflow.retrain = lambda *a: calls.append("retrain")
    layer2.compute = lambda: (pd.DataFrame(), {})
    layer2.publish = lambda out: calls.append("publish")
    try:
        r = demo.reset()
    finally:
        (demo.common.bq_query, demo.ensure_tables, consent.set_consent, workflow.get_state, workflow.refresh_features,
         workflow.retrain, layer2.compute, layer2.publish) = saved
    check("Reset puts consent back through consent.set_consent", restored == [("H100000", 1)], restored)
    check("Reset republishes Layer 2 and does not rebuild features or retrain a model that is already the baseline", calls == ["publish"], calls)
    check("Reset marks the changes reverted", any("SET reverted = TRUE" in s for s in sqls))

    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
