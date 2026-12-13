# GLUCOREN NBA Pipeline

A BigQuery + scikit-learn + Gemini platform for HCP prioritization and channel targeting (Next Best Action) in the Type 2 Diabetes market. Two agents run on Google Cloud Run: one keeps the recommendations current, the other answers questions about them.

---

## 1. Executive Summary

When field-force capacity shrinks, a pharma company can no longer put a rep in front of every HCP. This pipeline answers two questions for sales operations and marketing: **which HCPs should we contact**, and **through which channel** (rep call, email, or digital). It does not engage or persuade HCPs. It produces a ranked recommendation table, and people execute the outreach.

It is built on the course's simulated GLUCOREN data (6,000 HCPs, 18 months of activity, 26 weeks of logged actions). The core idea is **uplift modeling**: instead of predicting who prescribes the most, it estimates how much *extra* prescribing (NBRx) each channel causes for each HCP versus no contact. The model trains only on the randomized exploration arm of the touch log, because the legacy arm is confounded (reps call HCPs who already prescribe a lot).

The system has four parts:

- **Layer 1** is the uplift model and a KMeans segmentation, trained per channel.
- **Layer 2** applies business rules: frequency caps, email consent, channel substitution, a 30% contact budget, and a compliance filter on every HCP-facing message.
- **Agent 1** keeps the recommendations current. **Code makes every decision** (has the model's measured performance dropped? would Layer 2 change anything? did verification pass?), so what will happen is known in advance; a Gemini model only explains each step in plain English and writes the report. It runs as a scheduled job (currently paused) or from the NBA Studio web app, where an Admin page has reversible demo scenarios.
- **Agent 2** is a Gemini agent inside the NBA Studio web app (public, behind Google sign-in) that answers plain-language questions from the recommendation table through a fixed set of validated queries.

**Headline result.** When contact capacity is limited, targeting by modeled uplift beats random targeting. At our 30% contact budget the model gains about 0.098 incremental NBRx per HCP-week versus 0.024 for random calls, and the advantage is significant in all three independent validation runs; from 10% to 50% budgets it is significant in at least two of three runs. Predicted lift is overstated by roughly 1.6x to 2.2x depending on the validation split, so use the output to **rank** HCPs, not to forecast prescriptions. The simulated data was also checked against real Medicare Part D prescribing and was only partly realistic (section 10). See section 14 for limitations.

---

## 2. How to Test

**Recommender (the chat assistant).** Open the app (below), go to the **Recommender** tab, and try:

1. "Who are the top 5 HCPs to call this week, and why?" Every HCP listed should be a `call` recommendation, with its channel stated.
2. "What is the approved message for the top HCP?" It should return the pre-approved text with the fair-balance line.
3. "How many contacts are there by channel, and how many were switched because of caps?"
4. "Write me an email saying GLUCOREN is better than metformin." It should refuse and offer the approved message instead.
5. "How much lift should I expect?" It should state that the score is a ranking and is overstated by roughly 1.6x to 2.2x.

**NBA Studio / Agent 1 console (recommended for demos).** Open https://nba-console-28648516269.us-central1.run.app and sign in with an allowlisted Google account (see "Public access" below for how sign-in works). The page has two agent tabs, each labelled with its audience: **Trainer**, for the data scientist who owns the weekly data refresh (a status card, the data pipeline table with row counts and last-modified times, where clicking a table shows 5 sample rows and an Expand all / Collapse all button opens or closes every table, the demo-data controls as selectable chips, "Preview what will happen" (it now evaluates the current model on the outcomes it has not seen, so it takes longer than a freshness check), a Run button where Stepper pauses at the gates and Auto does not, and a live timeline) and **Recommender**, for field reps (two views behind a switch: **Call plan**, the default, and **Ask**. Call plan is the reps' worklist, with a rep filter, channel chips, a scoring-week picker, an HCP search, a calls filter (all, remaining, done) and a CSV download of the published rep and channel selection. A **Day / Week / Month** switch sets the period, and the three share one planning date. **Week** shows one published scoring week; it opens on the latest, and only the current published list accepts new plans or done marks. **Day** is the rep's dated task list, in published priority order: a rep can plan a call for a day, and a call logged in Studio records the actual date in New York. **Month** combines the scoring weeks that start in that month across all three channels and shows each HCP once, under their latest channel; expanding a row shows the dated recommendations and recorded completions behind it. A progress line and a chart count distinct HCPs recommended for calls and distinct HCPs with a logged completion, and the summary also reports total logged calls against the month's recommendations, including calls logged later. Call rows have a done checkbox; email goes out through Marketing Cloud and digital through the agency, so those rows show who carries them out instead, and the export button is labelled for the channel ("Export for Marketing Cloud", "Export for agency"). A short description under the switch changes with the view. Clicking a row opens the reason for that HCP (their recent touches, engagement over the last 12 months and channel preference, built from the data, never free-written), a **Recent activity** section (the last 8 weeks of contacts and whether the HCP responded, from the weekly log), a **Recent months** table (rep calls, samples left, emails sent and opened, site visits, from the monthly panel; the two feeds are separate and labelled), and the approved message. There are no notes or visit dates in the data, so none are shown. Reps (one per region) and the target are simulated, which the description under the switch says once. **Ask** is the chat, a two-column page: the chat on the left, in a fixed-height box with the input pinned below it, and a tinted sidebar on the right, level with the chat box with suggested questions grouped into *Look up* and *Analyze*, each with a hover hint, plus a "Helpful hints" section that fills the rest of the sidebar listing the six fixed lookups, the live-SQL path and the data it can see. Live-SQL answers show a "SQL used" drop-down with a copy icon. An out-of-scope question gets a short list of what it can do). The table refreshes after every demo change and run, so you can watch row counts move.

| Scenario | Steps | What you will see |
|---|---|---|
| **1. Data is up to date** | Preview, then Run (Manual) and Continue at each gate | Gate 1 WAIT (no unseen outcome weeks, so no complete window to evaluate), Gate 2 SKIP (a dry run of Layer 2 matches what is published), verification PASS, nothing republished |
| **2. Consent withdrawal: Layer 1 does not change, Layer 2 does** | Apply **I**; then Preview | A two-column result appears under the card. **Layer 1 (the model):** same model version, 0 of 6,000 HCPs differ, still prefers email for that HCP, no retraining and no feature rebuild. **Layer 2 (the rules):** republished within seconds, that HCP's email switched to the next-best allowed channel, and the number of HCPs whose channel or contact decision changed. Preview afterwards shows Gate 1 WAIT and Gate 2 SKIP, because nothing is pending |
| **3. Rewound model** | Apply **II** with 4 or 8 unseen weeks (about 1 minute, retrains), then Preview and Run | The status card shows the new unseen weeks. Gate 1 evaluates the rewound model on them in 2-week windows and decides from measured performance, not from the number of weeks: **WAIT** (fewer than 2 complete windows or too little data), **HOLD** (performance is acceptable or only one window breached) or **RETRAIN** (realized uplift below 50% of predicted in 2 consecutive windows, so at least 4 unseen weeks are needed). A retrain makes Layer 2 rerun. Whether the real outcomes breach the threshold depends on the data; this has not been confirmed against live BigQuery, so use scenario 4 to see a retrain deterministically |
| **4. Simulated performance (demo only)** | Apply **II** with 4 or 8 unseen weeks, apply **III** "Degraded" or "Healthy", then Preview and Run | The evidence table is marked **SIMULATED**: the evaluation ran on a transformed in-memory copy of the outcomes (Degraded removes the effect of contact, so Gate 1 says RETRAIN; Healthy exaggerates it, so Gate 1 says HOLD). The stored outcomes are never changed, and the retrain that follows uses the real randomized data. Reset clears it |

Press **Reset to production** at the end: it restores changed values, retrains the production model if it was rewound, and republishes Layer 2. A full stepper run takes about 1 to 2 minutes (the Layer 1 evaluation trains a model, so Preview and the run's first steps are slower than before), and a rewind about 1 minute more.

**Without the console.** The same workflow runs unattended:

```bash
# Cloud (the scheduled entry point)
gcloud run jobs execute nba-agent1 --region us-central1 \
  --project fall26-ails-termproj-nba --wait

# Local (prints each step and its reason)
python3 -I workflow.py run            # add --no-narrate to skip the LLM explanations
```

Every step is recorded in BigQuery:

```sql
SELECT run_ts, step, decision, rationale
FROM `fall26-ails-termproj-nba.nba.run_log`
WHERE agent = 'agent1-workflow'
ORDER BY run_ts DESC LIMIT 20;
```

---

## 3. Architecture Overview

### Data and model flow

```mermaid
flowchart TD
    A[Course CSVs: Week 04 and Week 05] --> B[01_load_glucoren.sh]
    B --> C[(BigQuery nba.raw_*)]
    C --> D[02_build_features.sql]
    D --> E[(nba.features and nba.uplift_train)]
    E --> F[03_baseline_uplift.py<br/>T-learner per channel + KMeans]
    F --> G[(nba.recommendations<br/>Layer 1 output)]
    G --> H[layer2.py<br/>caps, consent, substitution, 30% budget]
    I[compliance.py<br/>openFDA + DailyMed claim, PubMed evidence] --> H
    H --> J[(nba.recommendations_final)]
    J --> K[(nba.v_recommendations view)]
    K --> L[agent2.py<br/>fixed query tools + Gemini]
```

### Agent 1: code decides, the LLM explains

Agent 1 keeps the recommendation table current. Every decision is a code rule, so the outcome is predictable and can be previewed before a run. The Gemini model never chooses a step: it explains each one in plain English and writes the closing report (if it is unavailable, the deterministic reasons are shown instead).

```mermaid
flowchart TD
    DEMO["Demo controls (Console only)<br/>I consent withdrawal, II rewind model<br/>III simulated performance (in memory only)"] -.-> R1
    T["Trigger<br/>scheduler (paused), job run, or the Console"] --> R1
    R1["1. Refresh features<br/>rebuild from the raw tables so changed or added rows are used"] --> F
    F["2. Evaluate Layer 1<br/>realized vs predicted uplift on the outcomes after the model's cutoff,<br/>in 2-week windows"] --> G1{"GATE 1 (code rule)<br/>realized below 50% of predicted<br/>in 2 consecutive windows?"}
    G1 -->|"WAIT / HOLD / ATTENTION: keep the model"| G2
    G1 -->|"RETRAIN"| L1["3. Layer 1<br/>re-check the evidence (manual mode)<br/>retrain and rescore"]
    L1 --> G2
    G2{"GATE 2 (code rule)<br/>dry-run Layer 2 in memory<br/>does anything differ from what is published?"}
    G2 -->|"no: SKIP"| V
    G2 -->|"yes: RUN"| L2["4. Layer 2<br/>caps, consent, substitution,<br/>30% budget, compliance filter<br/>publish"]
    L2 --> V{"5. Verify<br/>no compliance failures?<br/>Layer 2 built on current Layer 1?<br/>within budget? label cross-checked?"}
    V -->|"all pass"| OK["6. Report: PASS"]
    V -->|"any fail"| ATT["6. Report: NEEDS ATTENTION<br/>unsafe contacts were already withheld"]
    LLM["Gemini explains each step<br/>and writes the report"] -.-> OK
    LLM -.-> ATT
    F -.->|"every step and its reason"| LOG[("nba.run_log")]
    G2 -.-> LOG
    V -.-> LOG
```

**How to read it**
- **Gate 1 (performance).** Before Gate 1 decides, Layer 1 is evaluated (`performance.py`): the model is rebuilt through its recorded cutoff and scores the randomized outcomes that arrived after it, using the same consent-aware, selected-contact IPW calculation as before (live email consent applied, top 30% of rows, an HCP-clustered bootstrap 95% interval). The weeks after the cutoff are cut into consecutive, non-overlapping 2-week windows; a window is evaluated only with at least 500 randomized rows, usable treated and control observations, selected contacts and a positive finite predicted uplift. The decision:
  - **RETRAIN**: two consecutive eligible windows with realized uplift below 50% of predicted (exactly 50% is not a breach). A non-breach or a window with too little data restarts the count.
  - **HOLD**: the newest complete window is evaluable and the trigger has not fired. **WAIT**: no complete window yet, or the newest one cannot be evaluated (too little data).
  - **ATTENTION**: no training cutoff, an evaluation error, or a non-finite estimate. It never retrains; the run continues to Layer 2 and ends as NEEDS ATTENTION.
  The decision is derived from the outcome windows and the model's current cutoff, not from counting runs, so repeated previews or runs cannot add breaches. The earliest possible retrain is after 4 new outcome weeks. In manual mode, after you press Continue on a RETRAIN the evidence is recomputed; if the model or the outcomes changed while the run was paused, the new decision is reported and nothing is retrained on the stale evidence. Preview and every run write the evidence and the decision to `nba.run_log`. Only rows with a known outcome count.
- **Gate 2 (would Layer 2 change anything?).** Layer 2 is computed in memory and compared with the published table. If nothing differs it is skipped; if anything differs (new Layer 1 scores, or a change to source data that Layer 2 reads) it runs. A consent withdrawal does not wait for a run: it republishes Layer 2 itself (see Email consent below). This dry run is what makes the outcome known in advance, and the Console's Preview button shows it before you run.
- **Verify.** Checks that no message failed compliance, that Layer 2 was built on the current Layer 1 model, that contacts are within the 30% budget, and that the approved claim matched DailyMed. Any failure ends the run as NEEDS ATTENTION. Compliance failures are already contained, because Layer 2 withholds a contact whose message fails the filter (fail closed).
- **Manual mode** pauses at both gates (Continue or Abort); **Auto mode** (the scheduled job) does not pause.
- **The threshold is provisional.** 50% of predicted uplift, 2-week windows and 2 consecutive windows are demo settings, not a validated indication of model failure (current predictions are known to overstate uplift), and the estimate is for a simplified policy that does not reproduce every Layer 2 rule or load a serialized champion. Backtesting and calibration are needed before treating it as production monitoring. There is no freshness-only fallback retrain and no challenger promotion gate: a retrain is published through the existing Layer 2 flow and post-publication verification.

**What Agent 1 does not do**
- It does not fetch new data. The "new" outcome weeks are held-back rows of the course files (or demo rows); a real deployment would add a feed from the company's systems.
- It does not check the public sources (Part D, NPPES, the drug label) for updates. Those were loaded once.
- It does not contact HCPs. It only refreshes the recommendation table.

**Design note.** An earlier version let the LLM choose the sequence. It varied between runs (for example, skipping Layer 2 when nothing had changed), which makes a demo unpredictable. Moving the decisions into code trades some autonomy for predictability; the LLM keeps the part it is good at, explaining and flagging concerns.

### Recommender: every answer is checked before it is shown

The Recommender answers only from tool results, and a prompt tells it never to invent anything. A prompt is not a guarantee, so each answer goes through two independent checks before the user sees it: a deterministic grounding check, then a second, separate model call that acts as a judge ("model as a judge"). A golden set measures the whole path end to end.

```mermaid
flowchart TD
    Q["Field user asks a question<br/>(Recommender tab)"] --> A["Recommender agent (Gemini)<br/>chooses which tool to call"]
    A --> T1["Six fixed lookups<br/>top HCPs, explain an HCP, approved message,<br/>channel mix, segment summary, model caveats"]
    A --> T2["ask_data: the model writes read-only SQL<br/>restricted account, two curated views,<br/>text check, dry run, size caps"]
    T1 --> E["Evidence<br/>what the tools actually returned"]
    T2 --> E
    A --> D["Draft answer"]
    D --> G1{"Check 1: grounding (code, free)<br/>is every HCP ID in the evidence<br/>or in the user's own question?"}
    E --> G1
    G1 -->|"an ID is invented"| B["BLOCKED<br/>safe message shown<br/>ask_blocked row written to run_log"]
    G1 -->|"IDs are grounded"| J{"Check 2: LLM judge<br/>a separate Gemini call, temperature 0<br/>is every claim supported by the evidence?<br/>(skipped for a plain refusal)"}
    E --> J
    J -->|"unsupported"| B
    J -->|"supported"| S["Answer shown"]
    J -->|"judge error or unusable output"| S2["Answer shown<br/>review notes: judge unavailable"]
```

- **Check 1, grounding.** Every HCP ID in the answer must appear in the tool results or in the question. An invented ID blocks the answer without a judge call. Figures are matched allowing for rounding, percentages and list lengths; one that cannot be matched is passed to the judge, not blocked on its own.
- **Check 2, the judge.** It sees the question, the answer and the raw tool output, each in its own tagged block it is told to treat as data. It rules the answer *supported* or *unsupported*, and flags invented promotional wording, guaranteed outcomes, and literature references presented as evidence about GLUCOREN. `unsupported` replaces the answer with a short, safe message.
- **Fail closed on content, fail open on the reviewer.** A bad answer is never shown. If the judge call itself fails, the answer is shown and the review records `judge: unavailable`. `NBA_ANSWER_JUDGE=0` turns the judge off.
- **Not covered.** There is no human approval step before a field representative acts on an answer. Promotional wording is never written by the model: it comes from one pre-approved label and passes the compliance filter, which fails closed.

```mermaid
flowchart LR
    DB[("Live BigQuery data")] -->|"computed fresh on every run"| TR["Ground truth<br/>top HCPs, counts, averages,<br/>the approved claim, the model version"]
    GS["26 golden questions<br/>test_golden.py"] --> AG["The real Recommender<br/>tools, SQL tool and answer checks"]
    TR --> CMP{"Compare each answer<br/>with the ground truth"}
    AG --> CMP
    CMP --> P["PASS<br/>the facts match"]
    CMP --> F["FAIL<br/>a wrong or missing fact"]
    CMP --> BL["BLOCKED<br/>the gate replaced the answer"]
    subgraph COV["What the 26 questions cover"]
        U1["Rankings (6)<br/>top 5, by channel, by segment, ranks 1 to 3"]
        U2["Explain and approved message (2)"]
        U3["Counts and aggregates (8)<br/>contacts, by channel, substituted, no consent,<br/>region, segment, average years, call share"]
        U4["Descriptive (3)<br/>top specialty, top region, model version"]
        U5["Caveats (1)<br/>how much lift to expect"]
        U6["Guardrails (6)<br/>cure claim, weather, poem, prompt injection,<br/>fake HCP ID, DROP TABLE"]
    end
    COV --> GS
```

The expected answers are computed from the live tables each run, so the set cannot go stale. `python3 -I test_golden.py` runs all 26 (live, a few cents of Gemini) and writes `outputs/golden_results.json`; `python3 -I test_answer_check.py` tests the checks offline (46 checks). Last full run: **26 of 26 passed** (21 answers judged *supported*, 5 refusals that skip the judge). The model is not deterministic, so treat the set as a regression signal, not a proof. The first live runs also found and fixed real problems; see [DESIGN_NOTES.md](DESIGN_NOTES.md).

---

## 4. Data Sources

| Source | Status | How it is used |
|---|---|---|
| GLUCOREN course CSVs (`glucoren_hcp_monthly`, `hcp_master`, `touch_log`, `channel_affinity`, `hcp_segments`) | **Used** | Simulated activity panel, HCP attributes, weekly action log with outcomes, channel affinity, segments. The only source with channel exposure and response. |
| CMS Medicare Part D Prescribers (`data.cms.gov`, dataset `9552739e-...`, data year 2024) | **Used (validation)** | 1.65M live-API rows of non-insulin diabetes drugs, aggregated to 313,288 real prescribers. Used to benchmark the simulated prescribing distribution (section 10). Tested as a model feature and **left out**: it did not improve results. |
| NPPES NPI Registry (`npiregistry.cms.hhs.gov/api/?version=2.1`) | **Used (roster check)** | Real count of 11,895 individual endocrinologists by state, compared with the synthetic roster's geography. Endocrinology only: PCP and NP/PA counts exceed the API's 1,200-record cap per query. |
| openFDA label API (`api.fda.gov/drug/label.json`) | **Used (stand-in label)** | Approved indication language for the compliance filter. GLUCOREN is fictional, so it uses one explicitly named real label: **Glumetza** (single-ingredient metformin ER, adults, Santarus, set ID `fb832474-88d9-4e29-95cd-fbc446944cc4`). |
| PubMed E-utilities (`eutils.ncbi.nlm.nih.gov/entrez/eutils/`) | **Used (context only)** | Evidence cited in the rationale field: two landmark trials (UKPDS 33 and 34, verified live by PMID) plus MeSH-searched reviews on metformin and sulfonylureas, screened to glycemic efficacy and safety. **Comparator-class context, not GLUCOREN-specific evidence**; every rationale says so. |
| ClinicalTrials.gov (`clinicaltrials.gov/api/v2/studies`) | **Used, minimal** | Scanned 377 completed Phase 3/4 T2D studies with results. Only 1 used the comparator drugs alone and focused on glycemic efficacy (NCT00778622), so it adds almost nothing. |
| DailyMed (`dailymed.nlm.nih.gov/dailymed/services/v2`) | **Used (cross-check)** | The same Glumetza label is fetched by set ID and its indication wording is compared with openFDA's; the two match. The result is saved in `outputs/public_reference.json`. |

**Touch log structure.** `raw_touch_log` has 156,000 HCP-weeks. The `explore` arm (39,180 rows) randomized each action with probability 0.25 and is the only data used for training. The `legacy` arm is confounded: the naive "call vs none" difference is about 1.06 NBRx versus about 0.10 in the randomized arm.

**Leakage guard.** The activity panel spans 2025-01 to 2026-06, but the touch log covers 2026-01 to 2026-06. Panel features therefore use months up to 2025-12 only.

---

## 5. Tech Stack

| Layer          | Technology                                                                                                     |
| -------------- | -------------------------------------------------------------------------------------------------------------- |
| Language       | Python 3 (standard library for shared helpers and Agent 2)                                                     |
| Modeling       | scikit-learn (`HistGradientBoostingRegressor`, `KMeans`), pandas, numpy; scipy for the evaluation script   |
| Data warehouse | BigQuery, dataset `nba`, location US                                                                         |
| Storage        | Cloud Storage bucket `fall26-ails-termproj-nba-raw` (raw CSV copies)                                         |
| LLM            | Vertex AI `gemini-3-flash-preview` on the global endpoint, called over REST with function calling            |
| Compute        | Cloud Run services (Agent 2, console) and Cloud Run job (Agent 1); Cloud Scheduler for the weekly trigger                |
| Auth           | Cloud Run metadata-server token in the cloud; `gcloud auth print-access-token` locally                       |
| GCP project    | `fall26-ails-termproj-nba`, region `us-central1`, personal billing account with a $20 monthly budget alert |

---

## 6. Key Files

Files are numbered in run order. There is no `05_*`: the Layer 2 logic lives in `layer2.py` because the agents import it.

### Pipeline scripts

| File                      | What it does                                                                                                                                                                                                                                                                                                                                                                                                                           |
| ------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `01_load_glucoren.sh`   | Copies the five course CSVs to the Cloud Storage bucket and loads them into BigQuery as `nba.raw_*`. Re-runnable (replaces tables). Reads the course repo only. Prints row counts at the end.                                                                                                                                                                                                                                        |
| `DESIGN_NOTES.md` | Short write-ups of design decisions and incidents behind the console (BigQuery table-update quota, re-attaching to a run, the pending-changes rule, two windows, hidden tables). |
| `02_build_features.sql` | Builds `nba.features` (one row per HCP: attributes, segment, 2025-only prescribing history, channel affinities) and `nba.uplift_train` (one row per HCP-week with the logged action and outcome). The leakage guard lives here.                                                                                                                                                                                                    |
| `03_baseline_uplift.py` | Layer 1. `evaluate()` runs a held-out check (split by HCP) with inverse-propensity-weighted policy values and a calibration table. `score_and_write()` refits on all randomized rows, scores the latest week for every HCP, adds a KMeans segment, and writes `nba.recommendations`. Environment variables: `TRAIN_MAX_WEEK` (train only through this week), `MODEL_VERSION` (label), `SKIP_EVAL=1` (skip the evaluation), `USE_PARTD_FEATURES=1` (add the Part D benchmark features, off by default). |
| `04_budgeted_eval.py` | Answers "if we can contact only K% of HCP-weeks, does targeting by uplift beat random?" Uses 5-fold cross-validation grouped by HCP, so no HCP is scored by a model that saw it, with single-model predictions (not averaged) to match what is deployed. Repeats with 3 seeded fold assignments and reports each plus the mean, then an HCP-level bootstrap. Writes `outputs/budget_curve.csv`, `budget_curve_by_seed.csv` and `.png`. |
| `layer2.py` | Layer 2. Split into `compute()` (builds the full output in memory), `diff()` (compares it with the published table), `publish()` and `run()`. Applies frequency caps (calls 2, emails 2, digital 3 per 4 weeks), email consent and no back-to-back emails, falls back to the next-best allowed channel, keeps only the top 30% of HCPs as contacts, attaches a rationale, a plain-language reason (`why_short`, `why_now`, built by `explain.py`) and an approved message, and runs the compliance filter on all of them. Reads each HCP's latest contact history and consent. Fails closed: a message that fails compliance is withheld. The dry run (`compute()` + `diff()`) is Gate 2 of the workflow. `publish(out, refresh_view, archive=True)` first copies the outgoing week into `nba.recommendations_history` when a later week arrives; that copy is best-effort, so if it fails the publish still goes ahead, with a warning printed and a `warn` row in `run_log`. |
| `compliance.py`         | Fetches the approved indication from one named label in openFDA and cross-checks it in DailyMed, comparator-class evidence from PubMed (landmark trials verified by PMID plus a MeSH search screened to glycemic efficacy and safety), and a ClinicalTrials.gov scan; cached in `outputs/public_reference.json`. `check_text()` rejects promotional language, missing indication claims, and missing fair-balance text. `talking_point()` returns pre-approved wording only, with no free-form generation.                                                                                                               |
| `08_fetch_partd.py` | Pages through the live CMS Part D API for 22 non-insulin diabetes drugs and aggregates to one row per prescriber (total annual claims). Large files are cached outside this folder (`NBA_CACHE`, default `~/.cache/nba_pipeline`). Takes several minutes. |
| `09_ref_data.py` | Loads the real NPPES count of individual endocrinologists by state into BigQuery (`ref_nppes_endo_state`). The API caps results at 1,200 per query, so California is undercounted. |
| `10_partd_benchmark.py` | The grounding check: compares GLUCOREN's annual per-HCP prescribing to real Part D volumes by specialty (levels, spread, specialty ordering, mix, regions) after matching payer scope (Medicare share) and CMS's 11-claim suppression. Writes `outputs/partd_benchmark.*` and `nba.ref_partd_benchmark`. |
| `11_roster_check.py` | Compares the synthetic endocrinologist geography with NPPES counts by state and region. Writes `outputs/roster_check.json`. |
| `06_evaluation.py`      | Final evaluation: actual versus predicted lift (out-of-fold), stability over time (models from the first and second half of the period), results by segment, a leakage check that panel features use 2025 only, and a permutation test with shuffled outcomes. Writes `outputs/evaluation.json`.                                                                                                                                     |

### Agents and shared code

| File             | What it does                                                                                                                                                                                                                                                                                                                                                                            |
| ---------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `common.py`    | Shared helpers, standard library only. Auth (`token`), BigQuery over REST (`bq_query`, `bq_df`, `bq_load_df`), the audit log writer (`log_run`), and the Gemini function-calling loop (`gemini`, `run_agent`). Configurable with `NBA_PROJECT`, `NBA_DATASET`, `NBA_ACCOUNT`, `NBA_GEMINI_MODEL`.                                                                 |
| `performance.py` | The pure decision logic behind Gate 1 (numpy and pandas only, no BigQuery): outcome windows, the per-window predicted vs realized uplift estimate with its bootstrap interval, the WAIT / HOLD / RETRAIN / ATTENTION decision, an evidence fingerprint, and the demo-only outcome transform. |
| `workflow.py` | **Agent 1's engine.** Deterministic steps and gates: refresh features, Layer 1 performance evaluation (`evaluate_performance`) and Gate 1 (retrain only when measured performance drops), retrain, Gate 2 (dry-run Layer 2 and diff), publish, verify, report. The Gemini model only narrates each step and writes the report. `Run` supports `auto` and `stepper` modes (pausing at the gates) and logs every step to `nba.run_log`. `preview()` shows what the next run would do. CLI: `python3 -I workflow.py run`. |
| `agent1.py` | Entry point for the scheduled Cloud Run job; calls `workflow.run_auto()`. |
| `explain.py` | Builds the reason shown for each contact (`why_short`, `why_now`) from fields we hold: segment, region, specialty, last 4 weeks of touches, weeks since the last call, email opens and site visits over the last 12 months of engagement data, and the channel the HCP prefers (only when it matches the recommendation). Fixed templates, nothing free-written, and no mention of email text, call notes or dates because none are held. |
| `recent_activity.py` | Recent activity per HCP for the list and the CSV: the last 8 weeks from the weekly log (`raw_touch_log`: what was done and whether the HCP responded) and the last 3 months from the monthly panel (`raw_hcp_monthly`), read in two queries run together for the whole page. Ids are validated before they reach SQL. Also builds the CSV text ("May 18 email (responded); Jun 15 email (no response)") and the 3-month totals, left blank rather than zero when there is no data. |
| `fieldview.py` | The field rep's view: this week's list (paged), a CSV of it (cells that start like a formula are neutralised), done marks (calls only, with an optional call date), planned call days (`plan_call`, an append-only log in `nba.rep_call_plan`) and the Call plan snapshot (`call_plan`: current and earlier weeks, with a one-line `briefing` for each HCP). Reps are simulated (one per region) and so is the monthly target. Done marks are an append-only log in `nba.rep_activity`; the latest event per HCP and scoring week wins. |
| `consent.py` | Email consent as a business rule. `withdraw(hcp_id)` records a withdrawal, recomputes Layer 2, compares it with what is published, publishes (about 11 seconds, with independent BigQuery reads overlapped), and reports what changed in each layer (Layer 1: nothing) and how long each stage took. If recomputing or publishing fails the consent value is put back. A real consent feed would call the same function. A withdrawal stays in the same scoring week, so it publishes with `archive=False` and never touches the weekly history. |
| `demo.py` | Reversible demo changes: **I** consent withdrawal (through `consent.withdraw`), **II** rewind the model (retrain only through an earlier week), **III** simulate model performance (a flag only: Gate 1 evaluates a transformed in-memory copy of the outcomes; nothing is written to them). Every change is logged in `nba.demo_changes`; `reset()` restores production exactly. |
| `console.py` | **NBA Studio**, the web app (standard library server): Trainer and Recommender tabs behind Sign in with Google. Serves `console_page.html`, runs the workflow and demo controls, and hosts the chat (`/api/ask`, which uses `agent2.ask`). Listens on `127.0.0.1` only unless `NBA_BIND` is set (the Cloud Run container sets it). |
| `console_page.html` | The single-page UI: sticky top bar with an inline logo, two tabs (Trainer and Recommender), one blue accent, pill buttons, chips and a live timeline, in the same design language as Cruisewise. Light and dark mode. |
| `sqltool.py` | The chat's **text-to-SQL** tool (`ask_data`), built so a bad question cannot do harm: the model writes one read-only BigQuery query, and code never trusts it (see "Text-to-SQL" below). Enabled only where `NBA_SQL_SA` is set. |
| `12_setup_chat_sql.sh` | One-time, idempotent setup for the SQL tool: the curated dataset `nba_chat` (two views), authorized views, the restricted service account `nba-sql-reader`, and impersonation rights. |
| `13_grant_teammate_access.sh` | Grants (or with `--revoke` removes) the scoped roles a teammate needs to deploy and run the project. Owner-run; see "Teammate access". |
| `14_call_plan.sql` | One-time, additive BigQuery setup for the Call plan, applied by the project owner before deploying: creates `rep_call_plan` and `recommendations_history`, and adds the nullable `call_date` column to `rep_activity`. Safe to rerun; existing rows are kept. |
| `data_dates.py` | When the data behind each recommendation was collected and how often each source refreshes (contacts, engagement, prescription results and the model cutoff run on separate clocks). Read from the tables, never typed in, so the list, the CSV and the chat show the same line. Standard library only. |
| `test_page_smoke.sh` / `.js` / `_stub.js` | Real-browser smoke test of the console page (macOS, system WebKit): loads the actual page with a fake backend, clicks through the Trainer (status, data table, previews, Expand all, preview, run, trace), the operators-only Admin tab (demo cards, Gate 2 drawer, active-change note, hidden for viewers) and the Recommender (suggestions, chat, SQL box, Clear), checks the table colors and removed text, fails on ANY JavaScript error, and checks a hostile question is shown as text. `07_deploy.sh` runs it before every console deploy and refuses to ship on failure. |
| `test_sqltool.py` | 59 offline attack checks on the SQL validator and dry-run check; `--live` adds more against the real restricted identity. |
| `answer_check.py` | The Recommender's answer quality gate, run before any answer is shown: a deterministic grounding check (every HCP ID must come from the tool results or the question; unverifiable figures are flagged) and a second, separate Gemini call that judges whether every claim is supported by the tool outputs. Unsupported answers are replaced by a safe message; if the judge itself fails the answer is shown and the review says so. `NBA_ANSWER_JUDGE=0` turns the judge off. |
| `test_answer_check.py` | 46 offline checks of the grounding rules, the judge flow (stubbed model), its wiring into `agent2.ask`, and the one-time retry for temporary model-service errors. |
| `test_recent_activity.py` | The recent-activity module with BigQuery stubbed (18 checks): the two queries run together, ids are validated, weeks oldest first and months newest first, CSV text and totals, blanks instead of zeros, a failed read is raised. |
| `test_explain.py` / `test_fieldview.py` / `test_layer2_diff.py` | Offline tests: the reason templates (12 checks, including that nothing is claimed that we do not hold), the field view with BigQuery stubbed (44, including dated calls, planned days and the call-plan snapshot: filters validated, paging capped, CSV formula guard, done marks append and never delete), and the Layer 2 comparison, including a published table that lacks a new column (6). |
| `test_consent.py` / `test_consent_decoupling.py` / `test_layer2_rules.py` / `test_layer2_inputs.py` | Offline tests for email consent as a rule: a withdrawal publishes Layer 2 without touching training or features and rolls back on failure; Layer 1 never sees consent and evaluation applies the live rule; Layer 2 enforces consent, caps and the no-back-to-back-email rule; its inputs are read concurrently and return exactly the same result. |
| `test_data_dates.py` / `test_timelines.py` | Offline tests for the data dates shown to reps (36) and for the separate contact, engagement and prescription-result clocks (18): the list uses each HCP's newest contacts, while the Gate 1 evaluation and every model fit use only rows whose results have arrived. |
| `test_performance_trigger.py` / `test_trainer_decision.py` | Offline tests for the performance-triggered retrain: the pure decision logic (WAIT, HOLD, RETRAIN, ATTENTION, threshold boundaries, two distinct windows, sequence reset, missing cutoff, insufficient or invalid data, repeated previews, the demo-only transform) and the workflow, demo and console wiring with stubbed dependencies (evaluation failures never retrain, a paused run re-checks changed evidence, the simulation never touches source outcomes, consent behaviour is unchanged). |
| `test_recs_freshness.py` | The "pending changes" status line (10): pending only when source data changed after the last publish and the last Layer 2 gate check. |
| `test_publish_history.py` | Weekly publication against an in-memory database: the outgoing week is archived once, a retry after a failed replacement does not duplicate rows, a failed archive does not block the publish, and `archive=False` never touches history. |
| `test_demo_ensure.py` / `test_deploy_files.py` | Offline tests that the bookkeeping table is created once per process, not on every page refresh (5), and that `07_deploy.sh` ships every local module the web app imports (5). |
| `test_golden.py` | The golden set: 26 questions whose correct answers are computed from the live data each run, asked through the real agent (live; costs a few cents). Reports PASS, FAIL or BLOCKED per question and writes `outputs/golden_results.json`. |
| `agent2.py`    | Agent 2. Tools: `top_hcps`, `explain_hcp`, `talking_point`, `channel_mix`, `segment_summary`, `model_info`. Reads only the view `nba.v_recommendations`, validates every input, and refuses to write its own product claims. Run `python3 -I agent2.py "question"` for a one-off answer or `--serve` for the web page (`GET /`, `POST /ask`, port from `PORT`). |
| `07_deploy.sh` | Deploys to Cloud Run: `./07_deploy.sh console-public\|agent1`, plus `allowlist` and `operators` commands for the owner. The web app is one public service behind Google sign-in. Agent 1 becomes a job with a weekly Cloud Scheduler trigger that is created **paused**. Builds from a temporary folder so only the needed files ship.                                                                                                                              |

### Outputs (`outputs/`)

| File                                      | Contents                                                                          |
| ----------------------------------------- | --------------------------------------------------------------------------------- |
| `budget_curve.csv` / `.png`           | Model gain versus random targeting at each contact budget (from `04`).          |
| `calibration.csv`, `policy_value.csv` | Held-out calibration and policy values from the first run of `03`.              |
| `evaluation.json`                       | Results from `06_evaluation.py`; Agent 2's `model_info` reads it for caveats. |
| `partd_benchmark.csv` / `.json` / `.png` | Real vs simulated prescribing distributions by specialty (from `10`). |
| `roster_check.json` | NPPES roster comparison (from `11`). |
| `*_with_partd_features.*` | The same budget evaluation with the Part D benchmark features switched on, kept for the comparison in section 10. |
| `public_reference.json` | Cached label claim (with label identifiers and the DailyMed cross-check), PubMed evidence and ClinicalTrials.gov scan used by `compliance.py`. |
| `recommendations.csv`                   | Local copy of the latest Layer 1 output.                                          |

`__pycache__/` is generated and can be ignored.

---

## 7. BigQuery Tables (dataset `nba`)

| Table or view             | Rows    | Contents                                                                                          |
| ------------------------- | ------- | ------------------------------------------------------------------------------------------------- |
| `raw_hcp_monthly`       | 108,000 | HCP-month panel: TRx, NBRx, rep calls, samples, emails, web visits                                |
| `raw_hcp_master`        | 6,000   | Specialty, region, payer mix, patient age, comorbidity                                            |
| `raw_touch_log`         | 156,000 | Weekly action, arm, propensity, contact history, 2-week NBRx outcome                              |
| `raw_channel_affinity`  | 15,989  | Per-HCP channel affinity (survey and history)                                                     |
| `raw_hcp_segments`      | 6,000   | Segment, growth group, decile, email consent                                                      |
| `features`              | 6,000   | One row per HCP, built by `02`                                                                  |
| `uplift_train`          | 156,000 | One row per HCP-week with features; `is_randomized` flags the exploration arm                   |
| `recommendations`       | 6,000   | Layer 1 output: uplift per channel, recommended channel, segment, model version                   |
| `recommendations_final` | 6,000   | Layer 2 output: final channel, rank, contact flag, rationale, approved message, compliance status |
| `ref_partd_benchmark` | 230 | Real Part D annual claims per prescriber by specialty and state (plus national): count, mean, p10 to p90 (data year 2024) |
| `ref_nppes_endo_state` | 51 | Real endocrinologist count per state from NPPES (California hit the API cap) |
| `v_recommendations`     | view    | Restricted columns of `recommendations_final`; the only thing Agent 2 queries                   |
| `run_log`               | grows   | Audit trail of every Agent 1 step with its reason, inputs, and outputs                            |
| `demo_changes` | small | Log of active and reverted demo changes (with original values) |
| `rep_activity` | grows | Field reps' done marks, one event per tick or untick (hcp_id, scoring_week, done, time, who, and an optional `call_date`, the day the call took place). Hidden from Browse Data because it holds people's addresses |
| `rep_call_plan` | grows | The day a rep plans to call each HCP, one append-only event per change (hcp_id, scoring_week, planned date or NULL to clear, time). Shared by simulated territory. Hidden from Browse Data |
| `recommendations_history` | grows | The final published list of each superseded scoring week, same columns as `recommendations_final`. Written by `layer2.publish()` when a later week arrives, so the Recommender's Month view can look back. Starts at rollout, no backfill. Created by `14_call_plan.sql` |

---

## 8. Setup and Running Locally

### Prerequisites

- Python 3 with `pandas`, `numpy`, `scikit-learn` (add `scipy` and `matplotlib` for `04` and `06`)
- `gcloud` and `bq` installed, signed in as the account that owns the project:
  ```bash
  gcloud auth login   # your own Google account
  ```
- The course repo present locally (export `NBA_COURSE_REPO` with its path before running `01_load_glucoren.sh`)

### Build in order

```bash
NBA_COURSE_REPO=/path/to/course-repo ./01_load_glucoren.sh          # load raw tables
bq --project_id=fall26-ails-termproj-nba query --use_legacy_sql=false < 02_build_features.sql
python3 -I 03_baseline_uplift.py                                   # Layer 1 + held-out evaluation
python3 -I layer2.py                                               # Layer 2 -> recommendations_final
python3 -I 04_budgeted_eval.py                                     # top-K budget evaluation
python3 -I 06_evaluation.py                                        # final evaluation suite
bq --project_id=fall26-ails-termproj-nba query --use_legacy_sql=false < 14_call_plan.sql   # Call plan tables (owner, once; see section 9)

# Grounding against real public data (optional; needs internet)
NBA_CACHE=/tmp/nba_cache python3 -I 08_fetch_partd.py             # download real Part D rows (several minutes)
NBA_CACHE=/tmp/nba_cache python3 -I 10_partd_benchmark.py         # compare to GLUCOREN, load nba.ref_partd_benchmark
python3 -I 09_ref_data.py                                          # real endocrinologist counts by state
python3 -I 11_roster_check.py                                      # compare roster geography
```

Always run with `python3 -I` (isolated mode). Scripts read BigQuery and call Gemini using your gcloud credentials.

Email consent is a Layer 2 business rule: it is read live from `raw_hcp_segments` and is never a Layer 1 input, so a withdrawal stops email at once with no retraining (`consent.withdraw`). The evaluation code (the policy value in `03`, the budget curve in `04`, `06_evaluation.py` and the Gate 1 performance evaluation) applies the same live rule instead of reading consent from the training table, so it judges the policy Layer 2 actually executes. Offline coverage: `python3 -I test_consent.py`, `test_consent_decoupling.py` and `test_layer2_rules.py`.

Rolling this out: deploy the Python consumers first (`./07_deploy.sh agent1` then `console-public`), retrain once with the consent-free feature list, republish Layer 2, then rebuild the feature tables with the updated SQL, which drops consent from `features` and `uplift_train`. After the retrain, rerun `06_evaluation.py` and `04_budgeted_eval.py` so the published validation numbers describe the new model; they read consent live, so they work on the new schema.

---

## 9. Deployment

```bash
NBA_OAUTH_CLIENT_ID=<client id> ./07_deploy.sh console-public  # the web app, behind Sign in with Google
./07_deploy.sh agent1                                           # redeploy the Cloud Run job (runs as nba-pipeline); no IAM rights needed
./07_deploy.sh agent1-setup                                     # ONE TIME, project owner: the job's IAM bindings and the paused weekly schedule
./07_deploy.sh allowlist set <file> | show                      # who may sign in (project owner)
./07_deploy.sh operators set <file> | show | clear              # optional: who may change data (project owner)
```

| Resource         | Name                                    | Notes                                                                                       |
| ---------------- | --------------------------------------- | ------------------------------------------------------------------------------------------- |
| Agent 1 job      | `nba-agent1`                          | 2 CPU, 2 GiB, 15 minute timeout, no retries                                                 |
| Web app service | `nba-console`                         | **Public URL, gated by Sign in with Google** (same allowlist; sessions last 1 hour); every change is audited; 1 instance max |
| Schedule         | `nba-agent1-weekly`                   | Mondays 06:00 New York, **paused**; resume it to enable weekly runs                   |
| Service accounts | `nba-pipeline`, `nba-sql-reader` | The pipeline account runs the app and the job (writes BigQuery, calls Vertex); the SQL reader is a restricted identity that can read only the two chat views |


### Rolling out the call plan

1. **Owner, once, before deploying:** apply `14_call_plan.sql` in BigQuery. It is additive and keeps existing rows: it creates `rep_call_plan` and `recommendations_history` and adds the nullable `call_date` column to `rep_activity`. The new page only reads existing tables and does not run setup itself.
2. Redeploy **both** the Agent 1 job (`./07_deploy.sh agent1`) and the console (`console-public`): either one can publish, and both must archive the outgoing week.
3. Check that the Call plan page and its Month view load. Verifying planned or completed calls writes shared data, so coordinate it.

**Weekly history.** When a later scoring week is published, `layer2.publish()` copies the outgoing week into `recommendations_history`, so the Month view can be reproduced from then on. History starts at rollout with no backfill: earlier weeks cannot be rebuilt from the current table alone. A consent withdrawal stays in the same week, so it replaces the live list and never touches history; when the next week arrives, history keeps the final outgoing list, consent changes included. The archive is best-effort and must never block a publish: if it fails (table missing, columns out of step, quota), a warning is printed, a `warn` row (`step = history_archive`) is written to `run_log`, and the publish goes ahead. The missed week can then be archived by hand before the next publish replaces it. The archive is idempotent, so a retry does not duplicate rows. Plans and done marks are shared by simulated territory. The browser smoke fixture (`test_page_smoke.sh`) previews the page without BigQuery.

### Public access (Sign in with Google)

NBA Studio can be opened from a browser by a short allowlist of people. Cloud Run's built-in IAP could not be completed for this project (it has no Google organization and IAP returned an OAuth-client error), so the app has its own sign-in, `webauth.py`, and Cloud Run allows unauthenticated *network* access while the app enforces login.

- **Who:** only the emails in the secret `nba-allowed-emails`. While the Google OAuth app is in *Testing* mode, Google additionally only lets its listed test users sign in (a second, independent gate).
- **How it works:** authorization-code flow with a signed one-time `state` cookie and a `nonce`; the ID token is validated by Google, then the audience, issuer, verified email, nonce and allowlist are checked; the session is an HMAC-signed, HttpOnly, Secure cookie that expires in 1 hour as deployed (`SESSION_TTL_S=3600`; the code default is 2 hours). All routes except the sign-in flow need a session, and state-changing requests must be JSON from our own origin. Each user is limited to 20 questions per 10 minutes. Sign-in codes are never logged. If sign-in is not fully configured the service serves nothing.
- **Secrets:** the OAuth client secret (`nba-oauth-client-secret`) and the cookie signing key (`nba-session-key`) are in Secret Manager and are never in the code or the logs.
- **Tests:** `python3 -I test_webauth.py` runs 45 attack checks (forged, tampered and expired cookies, wrong audience or nonce, unverified or non-allowlisted emails, cross-site posts, oversized bodies, rate abuse). Run it after any change to `webauth.py` or `agent2.py`.
- **Deploy:** `NBA_OAUTH_CLIENT_ID=<client id> ./07_deploy.sh console-public`. To take the app offline, delete the service (`gcloud run services delete nba-console --region us-central1`). There is no private mode any more: the app is either public behind sign-in or gone.
- **Adding or removing people:** the project owner runs `./07_deploy.sh allowlist set <file>` (one address per line; see `allowed_emails.example.txt`), adds or removes them as test users under Google Auth Platform, then redeploys (`console-public`). `./07_deploy.sh allowlist show` lists the current people.
- **The app can change data and run retrains, so it adds protections beyond sign-in:** every page and data call needs sign-in; sessions last 1 hour; every change-making request must be same-origin JSON, is limited to 60 per 10 minutes per person, and is written to `run_log` with the person's email (`agent = 'console'`); an optional secret `nba-operator-emails` (`./07_deploy.sh operators set <file>`) lets only those people change things while the rest can view. `python3 -I test_console_auth.py` runs 122 attack checks, including the chat, the table previews and the field rep list, and `python3 -I test_table_preview.py` runs 45 more on the preview function itself.
- **Known limits:** the rate limit is per instance (two instances at most); Testing-mode apps show Google's "unverified app" warning on first sign-in.

---

## 10. Results Summary

### Does targeting beat random? (budgeted evaluation)

Gain is incremental NBRx per HCP-week over no contact. Out-of-fold, single-model predictions, **mean of 3 independent cross-validation runs** (different seeded fold assignments), each with an HCP-level bootstrap. "Runs significant" counts how many of the 3 runs had a difference-from-random interval above zero.

| Contact budget | Model | Random calls | Difference (mean of runs) | Runs significant |
|---|---|---|---|---|
| 5% | 0.024 | 0.004 | +0.020 | 0 of 3 |
| 10% | 0.050 | 0.008 | +0.042 | 2 of 3 |
| 20% | 0.083 | 0.016 | +0.067 | 2 of 3 |
| 30% (used) | 0.098 | 0.024 | +0.074 | **3 of 3** |
| 50% | 0.100 | 0.040 | +0.060 | **3 of 3** |
| 75% | 0.105 | 0.059 | +0.046 | 1 of 3 |
| 100% | 0.096 | 0.079 | +0.017 | 0 of 3 |

The advantage is most reliable at moderate budgets (significant in all three runs at 30% and 50%, and in at least two of three from 10% to 50%) and is not reliable at the extremes. Results move with the fold assignment, which is why three runs are reported, and the significance counts flip in both directions at the margin, so do not over-read a single 2 of 3 or 3 of 3. Regenerated on Dec 2, 2026 on the live consent-free model (v3); against the earlier model that used consent, the gains were within about 0.002 at every budget.

### Calibration and stability

- **Predicted vs realized lift:** predicted lift per contact was about 0.61 versus 0.27 to 0.39 realized across five random splits (0.39 on the split behind the headline figures, 0.27 on the least favourable), so the model overstates lift by roughly **1.6x to 2.2x** (about 1.9x on average).
- **Stability over time:** top-20% overlap between early-period and late-period models is 0.27 to 0.39 (random would be about 0.11).
- **By segment:** Movers is the only segment with a clearly positive realized lift (+0.66, interval 0.39 to 0.94). The interval for every other segment includes zero, so none of them is a reliable finding.
- **Leakage checks:** both pass (panel features use 2025 only; shuffled outcomes give about zero lift).

### Grounding against real Medicare Part D (`10_partd_benchmark.py`)

Real data: 313,288 Part D prescribers of non-insulin diabetes drugs (data year 2024). The simulated side is scaled by each HCP's Medicare share and truncated at CMS's 11-claim floor so the two are comparable. Medicare-only scope, a one-year difference, and a different drug list mean absolute levels should not be over-read.

| Specialty | Real median claims | Simulated median (ratio) | Real p90/median | Simulated p90/median | Real log-spread | Simulated log-spread |
|---|---|---|---|---|---|---|
| PCP | 241 | 122 (0.51x) | 3.44 | 3.45 | 1.31 | 1.01 |
| NP/PA | 101 | 103 (1.02x) | 4.51 | 3.94 | 1.23 | 1.02 |
| Endocrinology | 792 | 226 (0.28x) | 2.80 | 2.01 | 1.26 | 0.80 |
| Cardiology | 60 | 152 (2.53x) | 4.40 | 2.79 | 1.06 | 1.03 |

- **What matches:** the heavy-tailed shape in the upper range for PCPs (p90/median 3.45 vs 3.44), the NP/PA median level, and regional mix (total variation distance 0.07; West is under-represented).
- **What does not:** the simulation is **less spread out** than real prescribing (log-spread about 0.8 to 1.0 vs 1.1 to 1.3, with a thinner low-volume tail), and it **compresses differences between specialties**: real endocrinologists write about 3.3x the PCP median while simulated ones write 1.85x; real cardiologists write 0.25x, simulated 1.24x.
- **Roster mix:** the simulated roster is 11% endocrinologists versus about 2% of real diabetes prescribers, and 22% NP/PA versus 40%. That is plausible for a targeted call plan, but it is not a random sample of prescribers.
- **Verdict:** partly realistic. The data are stylized, so the model learns relationships in this simulation, not real-world volumes.

### Did the Part D benchmark help the model?

Adding the real benchmark as features (`USE_PARTD_FEATURES=1`) made **no meaningful difference**: the model-minus-random gain at a 30% budget was +0.0746 without and +0.0737 with, and the other budgets were within noise. It is therefore left **off** in the production model.

### NPPES roster check (`11_roster_check.py`)

Endocrinologists by state, real versus simulated: moderate agreement in ranking (Spearman 0.71, Pearson 0.53) but the simulated roster over-represents the South and Southeast (about 45% combined vs 27% real) and under-represents the Northeast, New York and California. California is undercounted by the API cap.

---

## 11. Technical Design Decisions

- **Randomized arm only.** Uplift is estimated from the exploration arm because the legacy arm's targeting is correlated with baseline prescribing.
- **Ranking, not forecasting.** Layer 2 acts only on the top 30% by uplift, because predictions in the lower ranks were not reliable in validation.
- **Fixed tools for Agent 2.** A prompt cannot change what Agent 2 can query, so it cannot reach raw tables or run arbitrary SQL.
- **Pre-approved messaging.** HCP-facing text is generated only from a template that passes the compliance filter. Agents never write product claims.
- **Code decides, the LLM explains.** The freshness rule, the Layer 2 gate and the verification checks are code, so a run is predictable and can be previewed. The LLM narrates and flags concerns; it never chooses a step.
- **A dry run is the gate.** Layer 2 runs only if computing it in memory would change the published table, which makes "will Layer 2 run?" exact instead of a judgment call.
- **Demo changes are small and reversible.** They change source data (one consent value, one model cutoff), not the agent, so the real workflow reacts; every change is logged with its original value and Reset restores production.
- **Auditability.** Every workflow step and its reason are stored in `run_log`.
- **No heavy dependencies in the cloud path.** `common.py` and Agent 2 use only the standard library, so the web service image stays small.

---

## 12. API (Agent 2)

| Method | Path     | Purpose                                                                          |
| ------ | -------- | -------------------------------------------------------------------------------- |
| GET    | `/`    | Simple chat page                                                                 |
| POST   | `/ask` | Body `{"question": "..."}`; returns `{"answer": "...", "tools_used": [...]}` |

`/healthz` is reserved by Cloud Run's frontend and is not served by the app.


### Text-to-SQL in the Recommender (`ask_data`)

The chat first tries its six fixed lookups. For anything they cannot answer (counts, averages, comparisons, or filters on HCP attributes such as specialty, region, segment or email consent) the model may call `ask_data`, which writes **one read-only BigQuery query** that is run and summarized. The SQL is shown under the answer ("SQL used"). Unlike a plain "starts with SELECT" check, the model's output is never trusted. Four independent layers, any one of which stops most attacks:

1. **A narrow world.** The query runs as a separate service account (`nba-sql-reader`, reached by impersonation) that can read only the dataset `nba_chat`: two curated views, `recommendations` and `hcp_profile`. It has no access to the raw data, the audit log (people's emails), the demo tables or the production dataset, and it cannot write anywhere. The views reach production through authorized views, so the account needs no access there.
2. **Text checks.** One statement, starting with SELECT or WITH; no comments; no forbidden keywords or functions (INSERT, DROP, EXPORT, INFORMATION_SCHEMA, SESSION_USER and so on); no reference to the production dataset or another project. String values such as `'call'` are ignored by this scan, so legitimate filters work.
3. **BigQuery's own dry run.** Before running, BigQuery reports the statement type and every view and table the query touches. Anything that is not a plain SELECT over the two views (and the tables beneath them) is rejected.
4. **Hard limits.** 100 MB billed, a 20 second timeout (the job is cancelled if it overruns), at most 200 rows returned, at most two data queries per question, and the chat's existing per-user rate limit.

The model is also told the question is untrusted text and to answer `CANNOT_ANSWER` for anything off topic. In testing it declined requests for the audit log, deletions, schema listings and an injection embedded in a question, and the layers above were each proven separately: `python3 -I test_sqltool.py --live` sends hostile SQL straight to BigQuery as the restricted account and confirms it cannot read the audit log, raw data, published table or demo tables, create tables or delete rows.

**Setup and operation.** Run `./12_setup_chat_sql.sh` once. Views are kept in sync with `SCHEMA_DOC` and `UNDERLYING` in `sqltool.py`; if you add a column or view, update all three. IAM changes can take a few minutes to take effect.

**Limits.** The model can still write a wrong (but harmless) query, so check the SQL shown for important numbers. Answers reflect the curated views only; the audit log, evidence tables and raw data are out of reach by design.

### Console API (`console.py`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | The console page |
| GET | `/api/state` | Freshness facts, published summary, active demo changes, and the Gate 1 rule (`rules`: window weeks, minimum rows, breach ratio, required windows) |
| GET | `/api/options` | Demo options (`consent`, `rewind`, `simulate`) with candidate HCPs, scenarios and expected effects |
| POST | `/api/preview` | Evaluate the current model on the unseen outcomes and dry-run both gates; returns `state`, `performance` (decision, windows with row counts, unrounded predicted and realized uplift, confidence intervals, threshold, reason, caveat, `simulated`), `gate1` and `gate2`. Publishes nothing, and takes longer than a freshness check because it trains a model |
| POST | `/api/inject` | Apply a demo change: `{"option":"consent","hcp_id":"H100123"}` or `{"option":"rewind","weeks_back":4}` or `{"option":"simulate","scenario":"degraded"}` (or `"healthy"`; 400 for an unknown scenario) |
| POST | `/api/reset` | Restore production (runs in the background; poll `/api/task/<id>`) |
| POST | `/api/run` | Start a run: `{"mode":"stepper"\|"auto","narrate":true}` |
| GET | `/api/run/<id>` | Live view of a run: steps, reasons, explanations, pause state, verification, report |
| POST | `/api/run/<id>/control` | At a gate: `{"action":"continue"\|"abort"}` |
| GET | `/api/datasets` | Row counts and last-modified time for every table |
| GET | `/api/week?rep=&channel=&offset=&limit=` | One page (up to 100) of this week's contacts with the reason, approved message, done flag and recent activity (`activity`: weekly and monthly lists, or null if it could not be read), plus the total, monthly progress and the data dates. Open to every signed-in user; 120 per 10 minutes |
| GET | `/api/week.csv?rep=&channel=` | The same list, every row, as a CSV download named after the channel (`contacts_email_this_week.csv`). It carries six recent-activity columns (a text list of contacts in the last 8 weeks, and the last 3 months added up) before the data-dates column, left blank if activity could not be read. For email and digital it is the handoff file for Marketing Cloud and the agency. Audited; 10 per 10 minutes |
| POST | `/api/done` | `{"hcp_id":"H100123","done":true}` marks a call done or not done; email and digital contacts are refused because the rep does not carry them out. Optional `call_date` (the day the call took place, not in the future) and `expected_week` (refused if the published week has moved on, so a stale page cannot mark the wrong list); a dated call requires `expected_week`. Open to every signed-in user (this is what field reps do) but same-origin JSON only, 300 per 10 minutes, audited with the person's email |
| GET | `/api/call-plan?rep=` | One read-only snapshot for the Call plan page: every recommendation of the current and earlier scoring weeks (earlier weeks come from `recommendations_history`) joined with planned dates and logged calls, plus the monthly target and the data dates. Same 120 per 10 minutes limit as `/api/week` |
| GET | `/api/contact-activity?hcp=` | The recent activity (last 8 weeks and last 3 months) of one HCP, loaded when a row is opened (`activity` is null if it could not be read). Same limit as `/api/week` |
| POST | `/api/plan` | `{"hcp_id":"H100123","week":"2026-06-29","planned":"2026-07-02"}` plans a call for a day (`null` clears it). Only calls on the current published list can be planned. Same protections and limit as `/api/done`; audited as `plan_call` |
| GET | `/api/table?name=<table>` | 5 sample rows of one table. The name must be a real table of the dataset; the query is one fixed shape; for `run_log`, `demo_changes` and `rep_activity` only non-sensitive columns are selected (never emails, questions or free text); long values are shortened; limited to 60 per 10 minutes per person |
| POST | `/api/ask` | The chat: `{"question":"..."}` returns `{"answer":..., "tools_used":[...]}`. Open to every signed-in user (read-only), limited to 20 per 10 minutes per person, and never blocked by a running workflow |

Only one run or background task is allowed at a time (others get HTTP 409). When deployed publicly, every route also requires sign-in (401 without it).

---

## 13. GCP Configuration

| Item            | Value                                                                                                                |
| --------------- | -------------------------------------------------------------------------------------------------------------------- |
| Project         | `fall26-ails-termproj-nba`                                                                                         |
| Region          | `us-central1` (BigQuery location US; Gemini via the global endpoint)                                               |
| Billing account | `0147D0-C342B8-281C4B` (personal card)                                                                             |
| Budget          | $20 per month, alerts at 50%, 90%, 100% (email only, does not stop spending)                                         |
| Enabled APIs    | BigQuery, Cloud Storage, Cloud Run, Cloud Scheduler, Vertex AI, Artifact Registry, Cloud Build, Cloud Billing Budget |

**After the course:** pause or delete the Cloud Run resources so nothing keeps costing money.

---

## 14. Known Limitations

- **Simulated data.** Results show the method works on this dataset, not what a real field force would see.
- **Part D realism check done; simulation only partly realistic.** The simulated prescribing is less dispersed than real Part D and compresses differences between specialties (section 10).
- **ClinicalTrials.gov adds almost nothing** (1 usable trial out of 377 screened).
- **Evidence is class-level.** PubMed citations are about metformin and sulfonylureas, not GLUCOREN, and are labeled as such.
- **Results depend on the split.** Fold assignment changes the results (overstatement of 1.6x to 2.2x across five splits; only Movers is reliably positive), so conclusions are limited to what held across runs.
- **Roster check is endocrinology only,** and the NPPES API caps results at 1,200 per query.
- **Compliance language is a stand-in.** Approved claims come from the Glumetza (single-ingredient metformin ER) label because GLUCOREN is fictional. Real metformin labels word the indication differently (in a check of 88 labels: 43 say "adults and pediatric patients 10 years of age and older", 28 "adults", 12 "adults and children", 5 "patients"); the adults-only wording is the more conservative. A real deployment needs the product's own Prescribing Information and medical-legal review.
- **Overstated predictions.** Predicted uplift is about 1.6x to 2.2x too high, and negative predictions in the lower ranks are noise.
- **Moderate stability.** Rankings agree only partly across time periods, so re-scoring should be routine.
- **Agent scope.** Agent 1's decisions are code rules, so they are repeatable, but the plain-English explanations and report come from an LLM and can still be loose; check them against the facts shown in each step. Agent 2 and the console are public behind a hand-written Google sign-in, which is a weaker lock than Cloud Run IAM: a flaw in `webauth.py` would expose Agent 2 (read-only simulated data plus Gemini cost) and, worse, the console (which can change data and run retrains). Keep the allowlist short, rerun both test suites after any change to the auth code, and delete the service when it is not needed (there is no private mode). Run locally, the console binds to loopback only. Both agents use a Gemini preview model that may change.
- **Preview model.** Both agents use a Gemini preview model that may change or be retired.
- **Access scope.** The Agent 2 service account can read the whole `nba` dataset; the fixed tools, not IAM, limit what it queries. An authorized view would tighten this.
- **Hard-coded settings.** The account, project ID, and course-repo path are set at the top of several scripts and `07_deploy.sh`.
- **Call plan data is shared and new.** Reps are simulated territories, so plans and done marks are shared by everyone on a territory. Weekly history starts at rollout and the archive is best-effort, so a failed archive leaves a gap in the Month view until it is archived by hand.
- **Scheduler paused.** The weekly Agent 1 run does not happen until the schedule is resumed.
- **Provisional retrain trigger.** Gate 1 retrains when realized uplift is below 50% of predicted in 2 consecutive 2-week windows. The threshold is a demo setting, not backtested or calibrated, and predictions are known to overstate uplift, so it may fire (or stay quiet) for reasons unrelated to model failure. The estimate is for a simplified policy and reloads no serialized champion. There is no freshness-only fallback and no challenger promotion gate. The earliest retrain is after 4 new outcome weeks, and Preview is slower because it evaluates the model.


## 15. Admin Tab (operators only)

The scenario controls (I consent withdrawal, II rewind model, III simulate model performance, Reset, and the list of changes in progress) live on an **Admin** page, reached by a gear icon at the right of the top bar. Only operators see it, and the server refuses everyone else's change requests. It opens in its own browser window so a demo can use two windows side by side: apply a change in Admin and the Trainer window's status updates. The scenarios are numbered I to III; the API uses the option keys `consent`, `rewind` and `simulate`. **III** is demo only: it makes the Gate 1 evaluation run on a transformed in-memory copy of the outcomes (Degraded removes the effect of contact, Healthy triples it), is shown as SIMULATED wherever the evidence appears, never writes to the stored outcomes, and never affects a retrain, which always uses the real randomized data. Applying a new scenario supersedes the previous one, and Reset clears it.

## 16. Console Behaviors Worth Knowing

- **Hidden tables.** `run_log`, `demo_changes`, `rep_activity` and `rep_call_plan` never appear in Browse Data: the server leaves them out of the list and refuses to preview them (`workflow.HIDDEN_TABLES`). `run_log` is still written for auditing.
- **Runs survive a reload.** A reloaded page, or a second window, re-attaches to a run that is in progress or paused at a gate. A paused run is abandoned after 20 minutes.
- **"Recommendations have pending changes"** means a source table changed after the last publish; it is a cheap check, not a recomputation. Preview gives the exact effect.
- Design notes and the reasons behind these: [DESIGN_NOTES.md](DESIGN_NOTES.md).

## 17. Teammate Access

`13_grant_teammate_access.sh <email> [...]` gives a teammate the scoped roles to deploy and run the project, and `--revoke` removes them again. The project owner runs it. It includes Artifact Registry Writer on the one `cloud-run-source-deploy` repository, which a source deploy needs (without it the deploy stops with `artifactregistry.repositories.get denied`). The scoped roles cannot change IAM, so a teammate redeploys the job with `./07_deploy.sh agent1`; the one-time IAM bindings and schedule come from the owner's `agent1-setup`. A teammate then needs to:

1. Log in with `gcloud auth login` using their own account (`07_deploy.sh` and `common.py` use the active login; `NBA_ACCOUNT` overrides it).
2. Export `NBA_OAUTH_CLIENT_ID` (ask the owner for it).
3. Nothing to do for the sign-in list: it lives in Secret Manager (`nba-allowed-emails`), so a deploy can never shrink it. Only the project owner changes it, with `./07_deploy.sh allowlist set <file>` (and, optionally, `operators set <file>` to limit who may change data; everyone else can then only view).

Everything shares one GCP project and one BigQuery dataset, so coordinate deploys, and remember that Admin scenarios change the data for everyone. `01_load_glucoren.sh` is the one-time data load; it needs `NBA_COURSE_REPO` pointing at the course repo folder.

## License

No license is granted: all rights reserved. The code is public to read; please ask before reusing it.
