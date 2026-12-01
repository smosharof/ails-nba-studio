"""Plain-language reasons for a recommendation, built only from facts we hold about the HCP.

Nothing here is free-written: every sentence is a template filled with a field from the data (recent touches,
engagement over the last 12 months, channel preference, segment), so each figure can be checked against the table it came from. We hold no email
text, call notes or meeting dates, so none are ever mentioned.

  explain(row, cutoff)  ->  (short, long)
      short: one line for a list ("Movers; 3 wk since last call; opens 43% of emails")
      long : the reason shown when a row is opened (3 to 5 short sentences)
"""
import math

NO_CALL_ON_RECORD = 52     # the data uses weeks_since_call = 99 for "never called"; anything this long reads the same
# Which stored channel-affinity values support which recommended channel. A preference is mentioned only when it matches.
AFFINITY_FOR = {"call": {"rep_call": "rep calls", "remote_call": "remote calls"},
                "email": {"approved_email": "approved email"},
                "digital": {"digital_banner": "digital banners", "webinar": "webinars"}}


def _num(v):
    """A float, or None when the value is missing or NaN."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def _recency(weeks):
    w = _num(weeks)
    if w is None or w >= NO_CALL_ON_RECORD:
        return "No call on record."
    w = int(w)
    return "Last call was this week." if w == 0 else f"Last call was {_plural(w, 'week')} ago."


def _touches(row):
    c, e, d = (int(_num(row.get(k)) or 0) for k in ("calls_4w", "emails_4w", "digital_4w"))
    digital = f"{d} digital touch" + ("" if d == 1 else "es")
    return f"In the last 4 weeks: {_plural(c, 'call')}, {_plural(e, 'email')} and {digital}."


def _engagement(row):
    rate, visits = _num(row.get("open_rate_12m")), _num(row.get("web_visits_mo_12m"))
    parts = []
    if rate is not None:
        parts.append(f"opened {int(round(rate * 100))}% of the emails sent to them")
    if visits is not None:
        parts.append(f"visited the site about {visits:.1f} times a month")
    return ("In the last 12 months they " + " and ".join(parts) + ".") if parts else ""


def _preference(channel, top_affinity):
    label = AFFINITY_FOR.get(channel, {}).get(str(top_affinity))
    return f"Their strongest stated channel preference is {label}." if label else ""


def _substitution(row):
    orig, why = row.get("substituted_from"), str(row.get("blocked_reason") or "")
    if not orig or str(orig) == "None" or "blocked:" not in why:
        return ""
    detail = why.split("blocked:", 1)[1].split("->", 1)[0].strip()
    return f"The model's first choice, {orig}, is blocked this week: {detail}. {str(row['final_channel']).capitalize()} is recommended instead."


def explain(row, cutoff):
    """(short, long) for one contact. `row` is a mapping with the fields used below; missing ones are simply left out."""
    seg = row.get("segment") or "HCP"
    where = ", ".join(str(x) for x in (row.get("specialty"), row.get("practice_setting")) if x and str(x) != "nan")
    region = row.get("region")
    who = f"{seg} HCP" + (f" in the {region}" if region else "") + (f" ({where})" if where else "") + "."

    rate = _num(row.get("open_rate_12m"))
    short = [str(seg)]
    w = _num(row.get("weeks_since_call"))
    short.append("no call on record" if (w is None or w >= NO_CALL_ON_RECORD) else f"{int(w)} wk since last call")
    if rate is not None:
        short.append(f"opens {int(round(rate * 100))}% of emails")

    rec = f"Recommended: {row['final_channel']}, ranked {int(row['priority_rank'])} of {int(cutoff):,} contacts by estimated uplift."
    long = " ".join(x for x in (who, _touches(row), _recency(row.get("weeks_since_call")), _engagement(row),
                                _preference(row["final_channel"], row.get("top_affinity")), _substitution(row), rec) if x)
    return "; ".join(short), long
