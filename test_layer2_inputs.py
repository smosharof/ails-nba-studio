"""layer2.read_inputs() reads its six inputs at the same time and still returns exactly what the one-by-one version did.
Offline (BigQuery stubbed). Run:  python3 -I test_layer2_inputs.py"""
import sys
import threading
import time
sys.path.insert(0, ".")
import pandas as pd
import common
import layer2
PASSES, FAILS = 0, []


def check(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


DATA = {
    "rec": pd.DataFrame({"hcp_id": ["H2", "H1"], "uplift_call": [0.2, 0.1], "email_consent": [0, 0]}),        # a stale consent column
    "hist": pd.DataFrame({"hcp_id": ["H1", "H2"], "calls_4w": [1, 2], "emails_4w": [0, 1], "digital_4w": [0, 0],
                          "last_action": ["none", "call"], "weeks_since_call": [3, 0], "segment": ["Core", "Movers"]}),
    "consent": pd.DataFrame({"hcp_id": ["H1", "H2"], "email_consent": [1, 0]}),
    "who": pd.DataFrame({"hcp_id": ["H1", "H2"], "region": ["West", "South"], "specialty": ["PCP", "NP/PA"], "practice_setting": ["IDN", "FQHC"]}),
    "eng": pd.DataFrame({"hcp_id": ["H1"], "open_rate_2025": [0.4], "web_visits_mo_2025": [3.0]}),
    "aff": pd.DataFrame({"hcp_id": ["H2"], "top_affinity": ["rep_call"]}),
}
BY_SQL = {sql: name for name, sql in layer2.INPUT_QUERIES.items()}


def main():
    seen, threads, running, peak = [], set(), [0], [0]
    lock = threading.Lock()

    def fake_df(sql, delay=0.3):
        name = BY_SQL[sql]
        with lock:
            seen.append(name); threads.add(threading.get_ident()); running[0] += 1; peak[0] = max(peak[0], running[0])
        time.sleep(delay)
        with lock:
            running[0] -= 1
        return DATA[name].copy()

    saved = common.bq_df
    common.bq_df = fake_df
    try:
        t0 = time.time()
        out = layer2.read_inputs()
        dt = time.time() - t0
    finally:
        common.bq_df = saved
    check("all six inputs are read", sorted(seen) == sorted(layer2.INPUT_QUERIES) and len(seen) == 6, seen)
    check("they run at the same time, not one after another", peak[0] >= 4 and dt < 1.2, (peak[0], round(dt, 2)))
    check("the result is right: one row per HCP, sorted, with every input joined", out.hcp_id.tolist() == ["H1", "H2"] and out.region.tolist() == ["West", "South"]
          and out.calls_4w.tolist() == [1, 2] and out.uplift_call.tolist() == [0.1, 0.2] and out.top_affinity.tolist()[1] == "rep_call", out.to_dict("list"))
    check("consent comes live from the segments table, not from the old recommendation row", out.email_consent.tolist() == [1, 0], out.email_consent.tolist())
    check("a missing engagement or affinity row stays empty, as before", out.open_rate_2025.isna().tolist() == [False, True] and out.top_affinity.isna().tolist() == [True, False])

    def failing(sql):
        if BY_SQL[sql] == "who":
            raise RuntimeError("bq down")
        return DATA[BY_SQL[sql]].copy()
    common.bq_df = failing
    try:
        layer2.read_inputs(); err = None
    except RuntimeError as e:
        err = str(e)
    finally:
        common.bq_df = saved
    check("a failed read still raises, it is not swallowed", err == "bq down", err)
    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
