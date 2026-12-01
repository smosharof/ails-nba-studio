#!/usr/bin/env python3
"""Email consent as a business rule.

Consent is not a model input. Layer 1 (the uplift model) never sees it; Layer 2 reads it live from the source table
(nba.raw_hcp_segments) and blocks email for anyone without it. So a withdrawal needs no retraining and no feature
rebuild: record it, recompute Layer 2, publish. withdraw() does exactly that and reports what changed in each layer.

A real consent feed (CRM opt-outs) would call withdraw() too; the Admin page's "Consent withdrawal" is one caller.
"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import layer2  # noqa: E402

HCP_RE = re.compile(r"H\d{4,8}$")


def set_consent(hcp_id, value):
    """Write one HCP's email consent (1 or 0) to the source table."""
    if not HCP_RE.match(str(hcp_id or "")):
        raise ValueError("hcp_id must look like H100123")
    if value not in (0, 1):
        raise ValueError("consent must be 0 or 1")
    common.bq_query(f"UPDATE nba.raw_hcp_segments SET email_consent = {int(value)} WHERE hcp_id = '{hcp_id}'")


def _row(df, hcp_id):
    rows = df[df.hcp_id == hcp_id] if len(df) else df
    return rows.iloc[0] if len(rows) else None


def withdraw(hcp_id):
    """Record that an HCP withdrew email consent and republish Layer 2 at once. Never touches Layer 1.

    If recomputing or publishing fails, the consent value is put back, so the source and the published
    recommendations never disagree. Returns what changed in Layer 1 (nothing) and in Layer 2.
    """
    t0 = time.time()
    if not HCP_RE.match(str(hcp_id or "")):
        raise ValueError("hcp_id must look like H100123")
    row = common.bq_query(f"SELECT email_consent FROM nba.raw_hcp_segments WHERE hcp_id = '{hcp_id}'")
    if not row:
        raise ValueError(f"{hcp_id} is not in the HCP segment table")
    before = int(row[0]["email_consent"])
    if before == 0:
        raise ValueError(f"{hcp_id} already has no email consent")
    published = layer2.read_published()
    set_consent(hcp_id, 0)
    try:
        out, meta = layer2.compute()
        d = layer2.diff(published, out)
        layer2.publish(out)
    except Exception:
        set_consent(hcp_id, before)
        raise
    was, now = _row(published, hcp_id), _row(out, hcp_id)
    reason = now.blocked_reason if now is not None and isinstance(now.blocked_reason, str) and now.blocked_reason.strip() else None
    res = {
        "hcp_id": hcp_id, "email_consent_before": before, "seconds": round(time.time() - t0, 1),
        "layer1": {"model_version": str(now.model_version) if now is not None else None,
                   "model_channel": str(now.model_channel) if now is not None else None,
                   "hcps_changed": int(d["layer1_changed"]), "total": int(d["total"])},
        "layer2": {"hcps_changed": int(d["channel_or_contact_changed"]), "total": int(d["total"]),
                   "before": str(was.final_channel) if was is not None else None,
                   "after": str(now.final_channel) if now is not None else None,
                   "reason": reason, "examples": d["examples"]},
    }
    res["summary"] = (f"Email consent withdrawn for {hcp_id}. Layer 1 (model) unchanged: {res['layer1']['hcps_changed']} of {d['total']:,} HCPs differ. "
                      f"Layer 2 (rules) republished in {res['seconds']} s: {res['layer2']['hcps_changed']} HCPs changed; "
                      f"{hcp_id} {res['layer2']['before']} to {res['layer2']['after']}.")
    return res
