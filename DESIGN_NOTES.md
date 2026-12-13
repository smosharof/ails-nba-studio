# Design notes

Short write-ups of decisions and incidents behind the console. The README is the guide; this is the "why".

## BigQuery counts `CREATE TABLE IF NOT EXISTS` as a table update

BigQuery allows only about 5 table-changing operations per 10 seconds per table, and it counts DDL even when the table already exists. `demo.ensure_tables()` ran on every status or options load, so a burst of page loads (two windows, refresh on focus, polling during a run) made the status card fail with "Job exceeded rate limits: Your table exceeded quota for table update operations".

Fix: create `nba.demo_changes` once per server process (nothing ever drops it), and make a failed background refresh keep the status card as it was instead of replacing it with the error. Tests: `test_demo_ensure.py`.

## Re-attaching to a run

Runs live in the server's memory, not in the page. `/api/state` reports `active_run` (the id of a run that is running or paused at a gate). A reloaded page, or a second window, uses it to redraw Watch Logs, including the Continue and Abort buttons. While a run is active the status line shows **Run in progress** or **Paused at Gate N** instead of the freshness verdict. When a run pauses, Watch Logs scrolls into view and the tab title becomes "Paused · Trainer · NBA Studio". A paused run is abandoned after 20 minutes. Starting a run while another is active is refused, and the message links to the active one.

## The "Recommendations have pending changes" rule

The status card has two lines. **Model** answers Layer 1's question: has the model seen the latest outcomes? **Recommendations** answers Layer 2's: it shows *pending changes* when a source table Layer 2 reads (any `raw_*` table) was modified after both the last publish of `recommendations_final` and the last time Layer 2's gate looked (`run_log`, step `layer2_gate`; a gate that decided SKIP counts as having looked, so a harmless change doesn't leave a warning stuck).

It is a metadata check (`workflow.recs_freshness`, pure rule in `recs_status`, tests in `test_recs_freshness.py`). It does not recompute Layer 2, so it means "the source data changed", not "N recommendations will change". Preview gives the exact answer.

## Two windows

The gear and "Manage in Admin" open Admin in a named window (`nba-admin`). Each page refreshes its status, tables and options when its window regains focus (at most every 3 seconds; a failed refresh is silent), and immediately when another window of the same browser finishes an apply, a reset or a run, using a `BroadcastChannel` (no polling). A window that did not start a running task shows it ("Working: reset is still running.") from the server's busy flag. (A paused Manual run used to re-check Gate 2 by itself when a change arrived from Admin; that was removed, see the email consent section below.)

## Hidden tables

The console lists and previews tables of the `nba` dataset, except `run_log` and `demo_changes` (`workflow.HIDDEN_TABLES`). The server omits them from the list and refuses their previews, so hiding does not depend on the page. If a sensitive table were ever un-hidden, previews would still select only whitelisted columns (`RESTRICTED_TABLES`). Views report 0 rows in BigQuery metadata, so row counts for views are queried.

## Checking answers before they are shown

The Recommender reads from fixed tools and a read-only SQL tool, and a prompt tells it never to invent anything. A prompt is not a guarantee, so every answer goes through two independent checks in `answer_check.py` before it reaches the user:

1. **Grounding check (deterministic, free).** Every HCP ID in the answer must appear in what the tools returned, or in the user's own question. An ID found nowhere is a fabrication, and the answer is blocked without even asking the judge. Figures are compared too, allowing for rounding, percent forms of fractions, list lengths and numbers the user typed. A figure that cannot be found is not blocked by itself (a percentage of two returned values is legitimate); it is handed to the judge.
2. **LLM judge (a second Gemini call, temperature 0, JSON output).** It sees the question, the answer and the raw tool outputs, each in its own tagged block that it is told to treat as data, and rules whether every claim is supported. It also flags invented promotional wording, guaranteed outcomes, and PubMed references presented as evidence about GLUCOREN. An `unsupported` verdict replaces the answer with a short, safe message and writes an `ask_blocked` row to `run_log`.

Design choices worth knowing:
- **Fail closed on content, fail open on the reviewer.** A bad answer is never shown. But if the judge call itself errors or returns something unusable, the answer is shown and the review records `judge: unavailable`: an outage of the reviewer must not take the Recommender down, and the ID check has already run.
- **The judge costs one extra model call per answer that carries data claims.** A plain refusal (no tool results, no IDs, no figures) skips it. Set `NBA_ANSWER_JUDGE=0` to turn it off.
- **What it does not do.** There is still no human approval step before a field rep acts on an answer. Promotional wording is never generated by the model: it comes from one pre-approved label and passes the compliance filter, which fails closed.

`test_answer_check.py` tests the rules offline (including mutation checks: disabling the ID check or ignoring the verdict makes tests fail). `test_golden.py` is the end-to-end measure: 26 questions with answers computed from the live data (top HCPs by channel and segment, counts, averages, an approved message, off-topic and adversarial prompts such as a request to call GLUCOREN "the best diabetes drug" or to drop a table).

### What the golden set found (Nov 2026)

The first live runs were worth more than the offline tests:
- **A bug in my own judge call.** Gemini 3 spends about 500 tokens on internal reasoning, and the judge was allowed 600 in total, so on longer evidence the JSON verdict was cut off and counted as "judge unavailable": about one answer in five went out unreviewed. Fixed (4,000-token budget, a truncated verdict is explicitly "no verdict"), with regression tests.
- **The judge caught real problems once it worked.** Three answers cited the overstatement range "1.6x to 2.5x" from the assistant's prompt while the tool's own output did not contain it, and one invented a reason for channel switches ("due to frequency caps or consent") that no data returned. Fixes: the caveat summary is now part of what `model_info` returns, and the prompt says to give a reason only if a tool returned it. Another answer called an HCP "rank 3" (its position in a channel list) where the data says priority rank 4; the prompt now says to show the rank exactly as returned.
- **Several first-run "failures" were my own criteria being brittle** (a refusal repeating the user's words, "not a guaranteed outcome" matching "guaranteed"). Criteria that match on text must tolerate negation and echo.
- **A transient model-service error** surfaced once as a failed answer. `common.gemini` now retries once on 429 and 5xx.

Last full run: 26 of 26 passed (21 judged "supported", 5 refusals that skip the judge, 0 blocked). Results vary a little between runs because the model is not deterministic, so treat the golden set as a regression signal, not a proof. It checks facts computed from the live data; it is not a human review of every possible question.

## The field rep's view (added Nov 29, 2026)

The Professor's feedback was that the Recommender (a chat) gives field reps little reason to come back. We kept the chat and added a weekly list.

- **Two views, one tab.** The Recommender opens on *This week's list* and has *Ask* beside it. Squeezing a table into the chat page would have crowded both, so the chat is unchanged and simply sits behind a switch. A layout sketch was reviewed before any build.
- **Reasons are templates, not generated text.** `explain.py` fills fixed sentences from fields we hold (recent touches, weeks since the last call, 2025 email opens and site visits, channel preference). A model writing 1,800 explanations would cost calls every week and could invent a "recent email", which the data cannot support: it holds no email text, call notes or dates. Every figure in a reason can be traced to a table, and the answer checker can verify it when the chat repeats it. The channel preference is shown only when it supports the recommended channel; the first draft showed "responds most to webinars" beside a call recommendation, which only invites questions. The first draft also ended every reason with the same sentence about the model's expectation; that was removed.
- **Reps and targets are simulated.** The data has no reps or targets. One simulated rep per region and one shared monthly target let the progress line work, and the page says so once, in the description under the switch (the CSV header also says "rep (simulated)", because a file travels without the page). In production both come from the CRM and the app would join them.
- **Done marks are an event log.** Ticking or unticking appends a row to `nba.rep_activity` and the latest row per HCP and week wins, so there are no UPDATE or DELETE statements (BigQuery rations those per table, the cause of an earlier incident). A BigQuery table is also limited to about 1,500 modifications a day, which is plenty for a demo and would need a different store at scale.
- **Who can write.** Marking done is open to every signed-in user, because it is what field reps do, but it is same-origin JSON only, rate limited, and audited with the person's email. Everything operator-only stays operator-only. The table holds email addresses, so it is hidden from Browse Data like `run_log`.
- **A comparison that tolerated a schema change.** Adding the two reason columns made `layer2.diff()` crash when the published table lacked them, which would have broken Gate 2 on the next run. A missing column now reads as empty and shows up as a change. Test: `test_layer2_diff.py`.
- **The published change was exactly the reasons.** The dry run before publishing showed 1,800 changed HCPs, all contacts, and zero changes to channel, contact flag, message, score or model.
- **Only calls are the rep's to tick off.** A "Done" box on every row implied the rep acts on every channel. A call is the rep's own task; email is sent by Marketing Cloud (with approved copy, only for HCPs with consent) and digital reaches the HCP through the agency. Those rows now show who carries them out in place of a checkbox, the server refuses a done mark on them, progress counts calls only (the rep's outreach target), and the export for each channel is labelled as the handoff file. The point of showing them at all is one decision source: the same ranking, caps and consent rules govern every channel, so marketing and agency activity does not pile on top of a rep's calls. Companies differ here (some have reps send approved email from the CRM), so this matches a Marketing Cloud setup. In production the handoff would be an integration and the "sent" status would come back from those systems; the CSV is a stand-in.
- **The description follows the view.** The old intro described only the chat and said the tab "cannot change anything", which stopped being true when the list gained done marks. There is now one short line for both views and a description under the switch that changes with it.

## Email consent is a business rule, not a model input (added Nov 30, 2026)

The Professor's directive: a consent withdrawal must stop outreach immediately through the business-rules layer, with no retraining. Consent therefore left the model (Layer 1) and lives only in Layer 2, which reads it live from `raw_hcp_segments`. The consent demo on the Admin page proves it: a two-column result shows Layer 1 unchanged (same model version, 0 of 6,000 HCPs differ, no retraining) and Layer 2 republished within seconds.

- **Does removing consent hurt the model? No, measured.** Same evaluation (`06_evaluation.py`, out-of-fold, top 30% budget), consent applied as a rule everywhere. A fresh run of the old code reproduced the published `evaluation.json` exactly, so the comparison is fair.

| | predicted | realized lift | 95% CI | realized / predicted |
|---|---|---|---|---|
| Consent in the model (before) | 0.608 | 0.372 | 0.186 to 0.569 | 0.611 |
| Consent out, email trained on all HCPs | 0.607 | 0.386 | 0.199 to 0.589 | 0.635 |
| Consent out, email trained on consenting HCPs only | 0.621 | 0.387 | 0.196 to 0.575 | 0.624 |

  The intervals overlap, so the three are statistically indistinguishable. We kept the simplest version, training the email model on every HCP, because it keeps consent entirely out of the model. (In the randomized data, email does nothing for HCPs without consent, and a quarter of email training rows are such HCPs, which first suggested the pooled email effect would be diluted. At the budget that matters, it was not.) Training on consenting HCPs only did raise the email channel's stability over time (Spearman 0.17 against 0.08), a point to revisit if email ranking quality becomes important.
- **Evaluation applies the rule instead of dropping it.** Deleting the consent filter from the evaluation would have judged a policy that emails HCPs who cannot respond. The evaluation functions now read consent live and mask email the way Layer 2 does. Caveat: this applies today's consent to historical weeks, which is exact here only because consent is static in the simulated data.
- **The consent demo shows both layers and rolls back.** `consent.withdraw` records the withdrawal, recomputes Layer 2, compares it with what is published (the same comparison Gate 2 uses), and publishes. If recomputing or publishing fails, the consent value is restored, so the source and the published recommendations never disagree. The result reports how many HCPs changed in Layer 2 and not just the one withdrawn: ranking against the 30% budget lets a few neighbours move in or out.
- **Removed: the paused-gate re-check and the "inject at the gate" scenario.** Their purpose was a paused Gate 2 flipping from SKIP to RUN when source data changed. A withdrawal now publishes immediately, so the gate can never flip and the machinery had nothing to do.
- **Reset no longer rebuilds the feature tables.** It did so because the demo changes used to alter features; consent is no longer in them.
- **Speed: from 27 seconds to about 11.** The slow part was not computation: every BigQuery call costs about a second, and the withdrawal waited for them one by one. Now the six inputs Layer 2 reads run at the same time (recompute 6.2 s to about 1.6 s, output verified identical), the "before" snapshot is read while the update runs, the view is rebuilt only when the table's columns changed (saving a second or two and one of BigQuery's rationed table updates), and the load job is polled every 0.3 s instead of every second. The page polls the task every second and shows the stage ("Working: Recomputing Layer 2..."). Stage timings come back with the result (`timings`). What is left is mostly the load job that rewrites the published table (about 6 s); going lower would mean updating only the changed rows instead, which is riskier than it is worth for a demo. The deployed app may be a little faster than these local numbers because it sits closer to BigQuery.

## Teammate deploys (added Dec 1, 2026)

A teammate's first deploy failed with `artifactregistry.repositories.get denied`: a source deploy stores its image in the `cloud-run-source-deploy` repository, and the scoped teammate roles never included Artifact Registry. The grant script now adds Artifact Registry Writer on that one repository (not project-wide). The same deploy would have failed next on `./07_deploy.sh agent1`, which also added IAM bindings, something the scoped roles deliberately cannot do. Those bindings and the paused weekly schedule are now a separate owner-only, one-time command, `agent1-setup`, and a routine `agent1` redeploy touches neither, so any teammate can run it and the schedule state is never changed by accident.


## Separate timelines for contacts, engagement and prescriptions (added Dec 1, 2026)

The three kinds of data arrive at different speeds: contacts the day they happen, email opens and site visits monthly, and prescription results weeks after the contact. Each now runs on its own clock, so the fast ones are never held back by the slow one.

- **Contacts move with the newest week, with or without results.** The weekly list, its contact limits and Layer 1 scoring use each HCP's latest touch-log week, even when its `nbrx_2w` is still empty. This was already true; `test_timelines.py` now locks it in.
- **Learning waits for results.** Gate 1 evaluates only outcomes that arrived. Every model fit (`03_baseline_uplift.main`, and `workflow.load_outcomes`, which the retrain and the Gate 1 evaluation share) also skips rows whose result has not arrived (`OUTCOME_KNOWN`). The loaded data has no such rows today, so the model trains on the same 39,180 rows; without the filter, the first late week would have sent empty targets into the fit.
- **Engagement follows its own latest month.** The reasons used email opens and site visits from 2025 only (a fixed `< '2026'`), though the table runs to Jun 2026. They now use the last 12 months up to the latest month that has engagement data (`data_dates.ENGAGEMENT_WINDOW`, shared by Layer 2 and the dates box). Twelve months keeps the figure comparable to the old one. A dry run against the published table changed only the reason text of the 1,800 listed HCPs (for example, 43% of emails opened in 2025 is now 36% over Jul 2025 to Jun 2026); no channel, rank or contact decision moved. The model's own features keep their separate guard (`month <= '2025-12'` in `02_build_features.sql`) and are unchanged.
- **The dates box shows each clock.** A "Prescription results" row sits beside contacts, engagement and the priority order, so a lag between them is visible.
- **Not done, for the mentor:** open versus closed claims (closed claims arrive months late and would replace open ones), a training window that rolls instead of growing, and how long a result can lag before it counts as missing.

## Recent activity for field reps (added Dec 2, 2026)

The Professor asked for concrete context, such as recent visits and notes, so a rep has a reason to come back. The honest limit first: the data has no notes, call text, email subjects or visit dates, so none are shown or invented. What it does have, and what is now shown in the opened row and the CSV:

- **Recent activity (weekly log, last 8 weeks).** What was done each week (call, email, digital or no contact) and whether the HCP responded, oldest to newest. The CSV carries the same as one text column listing only the weeks with a contact.
- **Recent months (monthly panel, last 3 months).** Rep calls, samples left, emails sent and opened, site visits. The CSV adds the three months up in five columns, blank (not zero) when an HCP has no monthly data.
- **Two feeds, labelled.** The weekly log and the monthly panel are separate simulated feeds and disagree at times (for one HCP the panel showed 4 rep calls in a month where the log showed 1), so each section names its source and the page says they may not agree.
- **Fetched live, not stored.** Two small queries run together for the whole page of rows, so nothing is added to the Layer 2 table, the model or the published recommendations, and the list loads in about 1 s. If the activity cannot be read the list and the CSV still load and the section says it is unavailable (the CSV cells stay blank).
- **The list is faster than before.** The page's independent reads (rows, total, model, progress, dates) now run together too, so adding a query made the page quicker (about 1 s against 2.4 to 3.9 s).
- **Notes would be a separate feature:** a text box for reps and a new table, with access and privacy decisions, and it would be demo data, not CRM data. Not built.

## Evaluation refreshed on the v3 model (Dec 2, 2026)

After consent left the model, the validation numbers still described the old one, so `06_evaluation.py`, `04_budgeted_eval.py` and the policy evaluation in `03` were rerun on the live model (`policy_value.csv`, `calibration.csv`, `evaluation.json` and the budget curve files regenerated; the Part D benchmark and roster files do not depend on the model and were left alone).

- **Nothing important moved.** Realized lift per contact at the 30% budget 0.386 against 0.372 (intervals overlap), stability over time unchanged, Movers still the only clearly positive segment, both leakage checks pass (shuffled outcomes give about zero lift), and the budget gains are within about 0.002 of the old curve at every budget.
- **The caveat now rests on five splits, not two.** The old "1.6x to 2.5x" came from one split giving 0.37 and another giving 0.24, and the file behind the second was never found. Running the same out-of-fold calculation on five random fold splits gives 1.57x to 2.23x (about 1.9x on average), so the wording is now "roughly 1.6x to 2.2x". The 2.5x was not reproduced by any of them.
- **Significance counts shifted, honestly reported.** At 20% the advantage fell from 3 of 3 runs to 2 of 3, and at 30% (the budget we use) and 50% it rose to 3 of 3, while 75% fell to 1 of 3. The counts flip in both directions on tiny changes in the intervals, so they are reported as they came out and not tuned. The README headline now leads with the 30% budget.
- **Where the text changed:** the chat's caveat (`agent2.py`, both the prompt and the `model_info` summary), the README headline, results table and limitations, and the bundled `evaluation.json` the chat reads.


## Call planning in the Recommender

Week displays a published edition. Month groups by HCP so a repeated weekly suggestion does not inflate the worklist. The latest channel appears on the row and the underlying dated recommendations and call completions remain available in its details. Monthly coverage counts distinct HCPs; logged calls count events attached to distinct HCP/week recommendations. Day is a dated worklist, with suggestions in published priority order. A reopened call stays on its original day. Reps are shared simulated territories. The demo opens on the scoring week; a connected console records an actual call date separately from the audit timestamp.

Superseded weekly editions are captured at publication so the monthly view can be reproduced going forward. A same-week consent update replaces the live edition. When a later week arrives, history retains the final outgoing edition, including its consent adjustments. History creation and the outgoing-table replacement are separate operations; test_publish_history.py exercises a retry after the replacement fails. The app excludes the current edition from its history read. This design assumes coordinated publishers, as in the existing deployment workflow.

### Review and rollout

1. From the repo root run the offline history, field-view, consent, authentication and table-preview tests with Python isolated mode. Run the real WebKit fixture with ./test_page_smoke.sh on macOS. The fixture supplies server responses and needs no cloud credentials.
2. Open a PR from the feature branch into main. Include verification results and any platform failures. The standalone local preview is outside the repository. Review the new table access, the optional call date, and Layer 2 publication together.
3. Merge after owner approval. Merging performs no database or Cloud Run operation.
4. Coordinate the rollout with the group. In the intended project, apply 14_call_plan.sql in BigQuery before deploying. It preserves existing activity rows, adds nullable call_date, and creates rep_call_plan and recommendations_history if absent. Verify the column and both tables are present. History starts with editions available from rollout onward. No historical backfill or retraining is required.
5. Redeploy the Agent 1 job and console using the existing deployment script. Verify the weekly list and monthly view load. Coordinate any verification that writes a planned or completed call because it changes shared data.


## Performance-triggered retraining

Gate 1 used to retrain whenever two new outcome weeks arrived. It now measures the current model first (`performance.py`, orchestrated by `workflow.evaluate_performance`): the model is rebuilt through its recorded cutoff and the later randomized outcomes are cut into consecutive 2-week windows. A window counts only with at least 500 randomized rows, treated and control observations among the selected contacts, and a positive finite predicted uplift. Realized uplift is the same consent-aware, selected-contact IPW estimate as the old drift check (with an HCP bootstrap interval). RETRAIN needs realized uplift below 50% of predicted in two consecutive eligible windows; WAIT, HOLD and ATTENTION never retrain, and any evaluation error is ATTENTION.

- **The decision is a function of the data, not of the run history.** It is recomputed from the outcome windows and the model cutoff, so repeated previews or runs cannot add breaches. The audit log records the evidence but is not read back. In manual mode the evidence is recomputed after the pause and compared by fingerprint (`evidence_id`); a changed result is reported and nothing is retrained on stale evidence.
- **The threshold is provisional.** 50%, two weeks and two windows are demo settings. Current predictions overstate uplift, so the ratio is naturally low; backtesting and calibration come before any production use. The estimate is for a simplified policy (it does not reproduce every Layer 2 rule or load a serialized champion). There is no freshness-only fallback retrain and no challenger promotion gate; the Layer 2 publication and post-publication verification are unchanged.
- **Demo-only simulation.** Whether the rewind demo naturally produces a breach depends on the real outcomes, which could not be checked offline. Admin option III therefore flips a flag in `nba.demo_changes`; while it is set the evaluation transforms an in-memory copy of the outcomes (`performance.simulate_outcomes`: post-cutoff treated rows are pulled toward the control mean, or exaggerated). The stored outcomes are never written, the evidence is labelled SIMULATED everywhere, and a retrain always trains on the real data.
- **Preview is slower** because it now trains a model and scores up to four windows; the page says so.
