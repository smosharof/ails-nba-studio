# AGENTS.md (NBA Studio / GLUCOREN)

Pipeline for next-best-action recommendations: Layer 1 (uplift model), Layer 2 (business rules), Agent 1 (workflow), the console. README.md is the guide; this file holds what is non-obvious.

## Setup and running
- Python 3 with pandas, numpy, scikit-learn. Run everything isolated: `python3 -I <script>.py` (tests do `sys.path.insert(0, ".")`).
- BigQuery and Gemini go through `gcloud`; run `gcloud auth login` first. Nothing that reads BigQuery works offline; the offline tests stub it.
- Offline tests (each is a standalone script, exit code 1 on failure): `python3 -I test_*.py`, except `test_golden.py` (live, costs money) and `test_sqltool.py --live`. The page smoke test is `./test_page_smoke.sh` (macOS WebKit only).
- Deploy lists in `07_deploy.sh` are explicit: a new local module must be added there (`test_deploy_files.py` checks).

## Retraining decision (Gate 1)
- Retraining is triggered by measured performance, not by counting weeks. `workflow.evaluate_performance` runs before Gate 1 decides; the pure logic is in `performance.py`.
- Outcome weeks after the model cutoff are cut into non-overlapping 2-week windows. A window is eligible with at least 500 randomized rows, usable treated and control rows, selected contacts and a positive finite predicted uplift.
- Decisions: **RETRAIN** (realized uplift below 50% of predicted in 2 consecutive eligible windows; exactly 50% is not a breach; a non-breach or an insufficient window resets the count), **HOLD** (newest window evaluable, trigger not fired), **WAIT** (no complete window or the newest cannot be evaluated), **ATTENTION** (no cutoff, evaluation error, non-finite estimate; never retrains, the run still reaches Layer 2 and ends as `attention`).
- The decision is recomputed from the outcome windows and the cutoff, so repeated previews/runs cannot add breaches. The audit log (`nba.run_log`) records evidence but is not the source of persistence. Manual mode recomputes after the pause (`gate1_recheck`) and retrains only if the `evidence_id` is unchanged.
- The earliest performance retrain needs 4 new outcome weeks. There is no freshness-only fallback and no challenger promotion gate; Layer 2 publication and post-publication verification are unchanged.
- WARNING: 50% / 2 weeks / 2 windows are provisional demo settings, not a validated sign of model failure (predictions are known to overstate uplift). The estimate is for a simplified policy and does not reproduce every Layer 2 rule or load a serialized champion. Backtest and calibrate before treating it as production monitoring.
- Preview now evaluates the model (trains a model, scores up to 4 windows), so it is slower.

## Demo scenarios (Admin tab)
- I consent withdrawal (Layer 2 only, never touches Layer 1). II rewind the model (retrain through an earlier week; the later weeks become "unseen"). III simulate performance, **demo only**.
- III transforms an in-memory copy of the outcomes (`performance.simulate_outcomes`); source outcomes are never written, the trigger evidence is labelled SIMULATED, and a retrain afterwards uses the real randomized data. Reset clears it.
- Whether rewind alone produces a breach depends on the real outcomes and was not verified offline.

## Conventions
- Type hints on every signature; DRY and pythonic; `from __future__ import annotations` in new modules (the container runs 3.12 but local tests may run older Pythons).
- Consent is a Layer 2 rule read live from `raw_hcp_segments`; it is never a Layer 1 input.
- AI notes and scratch files belong in `.Codex/` (or `.claude/`), never the repo root.
