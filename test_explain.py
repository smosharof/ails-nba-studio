"""explain.py builds the reason shown for each recommendation from fields we hold. Offline. Run:  python3 -I test_explain.py"""
import math
import sys
sys.path.insert(0, ".")
import explain
PASSES, FAILS = 0, []


def check(name, cond, detail=""):
    global PASSES
    if cond:
        PASSES += 1
    else:
        FAILS.append(name)
        print("  FAIL:", name, detail)


BASE = {"segment": "Movers", "region": "Midwest", "specialty": "NP/PA", "practice_setting": "Health system / IDN", "calls_4w": 1,
        "emails_4w": 1, "digital_4w": 0, "weeks_since_call": 3, "open_rate_12m": 0.43, "web_visits_mo_12m": 5.5,
        "top_affinity": "rep_call", "final_channel": "call", "priority_rank": 1, "substituted_from": None, "blocked_reason": None}


def main():
    s, l = explain.explain(BASE, 1800)
    check("short line", s == "Movers; 3 wk since last call; opens 43% of emails", s)
    check("long has who, touches, recency, engagement, preference, recommendation",
          all(x in l for x in ("Movers HCP in the Midwest (NP/PA, Health system / IDN).", "1 call, 1 email and 0 digital touches", "Last call was 3 weeks ago.",
                               "In the last 12 months they opened 43% of the emails sent to them", "about 5.5 times a month", "strongest stated channel preference is rep calls",
                               "Recommended: call, ranked 1 of 1,800 contacts by estimated uplift.")), l)
    # a preference is only mentioned when it supports the recommended channel
    _, l2 = explain.explain({**BASE, "top_affinity": "webinar"}, 1800)
    check("a mismatched preference is left out", "preference" not in l2, l2)
    _, l3 = explain.explain({**BASE, "final_channel": "digital", "top_affinity": "webinar"}, 1800)
    check("a webinar preference supports digital", "webinars" in l3, l3)
    # never called, missing data
    s4, l4 = explain.explain({**BASE, "weeks_since_call": 99}, 1800)
    check("99 weeks reads as no call on record", "no call on record" in s4 and "No call on record." in l4 and "99" not in l4, (s4, l4))
    s5, l5 = explain.explain({**BASE, "open_rate_12m": float("nan"), "web_visits_mo_12m": None, "top_affinity": None}, 1800)
    check("missing engagement is left out, not invented", "opens" not in s5 and "12 months" not in l5 and "preference" not in l5, (s5, l5))
    s6, l6 = explain.explain({**BASE, "weeks_since_call": 0, "calls_4w": 2, "emails_4w": 0, "digital_4w": 1}, 1800)
    check("singular and plural", "2 calls, 0 emails and 1 digital touch." in l6 and "Last call was this week." in l6, l6)
    s7, l7 = explain.explain({**BASE, "weeks_since_call": 1}, 1800)
    check("one week is singular", "Last call was 1 week ago." in l7, l7)
    # substitution
    sub = {**BASE, "final_channel": "call", "substituted_from": "email", "blocked_reason": "email blocked: no email consent -> substituted call"}
    _, l8 = explain.explain(sub, 1800)
    check("substitution says what was blocked and why", "first choice, email, is blocked this week: no email consent. Call is recommended instead." in l8, l8)
    sub2 = {**sub, "substituted_from": "digital", "blocked_reason": "digital blocked: frequency cap (3 digital in last 4 wks >= 3) -> substituted call"}
    _, l9 = explain.explain(sub2, 1800)
    check("no nested parentheses", "((" not in l9 and "blocked this week: frequency cap (3 digital in last 4 wks >= 3). Call" in l9, l9)
    # nothing we do not hold is ever claimed
    low = l.lower() + l4.lower() + l8.lower()
    check("never mentions email text, notes or meetings", not any(w in low for w in ("subject line", "notes", "meeting", "conversation", "recent email")), low)
    check("no promises or superlatives", not any(w in low for w in ("best", "guarantee", "will increase", "expects")), low)
    print(f"\n{PASSES} checks passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
