"""layer2.diff(): what would change if the new output replaced the published one. Offline. Run:  python3 -I test_layer2_diff.py"""
import sys
sys.path.insert(0, ".")
import pandas as pd
import layer2
PASSES, FAILS = 0, []


def check(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


def frame(n=3, **over):
    rows = []
    for i in range(n):
        r = {"hcp_id": f"H10000{i}", "scoring_week": "2026-06-29", "model_version": "v2", "cluster": 1, "segment": "Core", "priority_rank": i + 1,
             "contact_flag": True, "model_channel": "call", "final_channel": "call", "substituted_from": None, "blocked_reason": None,
             "final_uplift": 0.5, "uplift_call": 0.5, "uplift_email": 0.1, "uplift_digital": 0.2, "rationale": "r", "why_short": "s", "why_now": f"w{i}",
             "message_guidance": "m", "evidence_pmid": "1", "evidence_title": "t", "compliance_ok": True, "compliance_note": "pass", "generated_at": "x"}
        r.update(over)
        rows.append(r)
    return pd.DataFrame(rows)[layer2.OUT_COLS]


def main():
    same = layer2.diff(frame(), frame())
    check("identical output means nothing to publish", same["publish_needed"] is False and same["changed_hcps"] == 0, same)
    d = layer2.diff(frame(), frame(why_now="a different reason"))
    check("a changed explanation counts as a change", d["publish_needed"] and d["changed_hcps"] == 3 and d["score_or_text_only_changed"] == 3, d)
    old = frame().drop(columns=["why_short", "why_now"])          # the table as published before the explanation columns existed
    d = layer2.diff(old, frame())
    check("a published table without the new columns does not crash the comparison", d["publish_needed"] and d["changed_hcps"] == 3, d)
    d = layer2.diff(old, frame(why_short="", why_now=""))
    check("...and empty new columns match a table that lacks them", d["publish_needed"] is False and d["changed_hcps"] == 0, d)
    d = layer2.diff(frame(), frame(final_channel="digital"))
    check("a channel change is still reported as one", d["channel_or_contact_changed"] == 3 and d["publish_needed"], d)
    check("generated_at alone never counts", layer2.diff(frame(), frame(generated_at="y"))["publish_needed"] is False)
    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
