## Summary

Email consent changes previously flowed through feature rebuilding into historical training rows and Layer 1 channel selection. Layer 2 also read consent from that training snapshot, so enforcement could wait for the training workflow.

Treat consent exclusively as a Layer 2 business rule. A demo withdrawal now reads the live source value and immediately republishes Layer 2 without refreshing features or retraining. Subsequent workflow runs should HOLD at Gate 1 and SKIP at Gate 2 when no other inputs changed and the model is fresh.

### Changes

- Remove `email_consent` from Layer 1 numeric features, channel-selection masks, drift selection, and the recommendations write. `choose(up)` selects the highest positive uplift independently of consent.
- Join live consent from `nba.raw_hcp_segments` in `layer2.read_inputs()`, retaining the defensive removal of stale consent from older recommendation tables.
- Compute and publish Layer 2 during `demo.inject_consent_withdrawal()` and return its summary under `layer2`.
- Remove consent from feature-build SQL, so the next rebuild removes it from `nba.features` and `nba.uplift_train`.
- Update demo expectations, README rollout instructions, and project conventions. Mark the historical evaluation masks in `04_budgeted_eval.py` and `06_evaluation.py` as TODOs; those scripts must be updated before rerunning against the new schema.
- Add 16 offline regression tests covering rule enforcement, live-source joins, consent-free training matrices/scoring/drift, and immediate demo publication. Postponed annotations preserve local Python 3.8 compatibility.

## Validation completed

All external calls in the new tests are mocked. These offline checks passed:

| Command | Passing tests/checks |
| --- | ---: |
| `python3 -I test_layer2_rules.py` | 9 |
| `python3 -I test_consent_decoupling.py` | 7 |
| `python3 -I test_layer2_diff.py` | 6 |
| `python3 -I test_demo_ensure.py` | 5 |
| `python3 -I test_recs_freshness.py` | 10 |
| `python3 -I test_answer_check.py` | 46 |
| `python3 -I test_explain.py` | 12 |
| `python3 -I test_fieldview.py` | 30 |
| `python3 -I test_table_preview.py` | 45 |
| `python3 -I test_console_auth.py` | 121 |
| `python3 -I test_sqltool.py` | 59 |
| `python3 -I test_webauth.py` | 45 |

`git diff --check` also passed. Cloud deployment, model refresh, schema migration, consent injection, and live golden tests have not been performed for this change.

## Existing GCP infrastructure

Read-only inspection during PR preparation confirmed the following. This is a point-in-time snapshot; recheck before rollout.

| Resource | Role / observed state |
| --- | --- |
| Project `fall26-ails-termproj-nba` | Existing project; accessible with the current local Google login |
| Region `us-central1` | Cloud Run service/job and scheduler location |
| Cloud Run service `nba-console` | Trainer, Recommender, Admin; ready revision `nba-console-00062-zsb` receiving 100% of traffic |
| Cloud Run job `nba-agent1` | Pipeline entry point; latest recorded execution `nba-agent1-k64w4` succeeded |
| Scheduler `nba-agent1-weekly` | Mondays 06:00 America/New_York; currently **PAUSED** |
| Service account `nba-pipeline@fall26-ails-termproj-nba.iam.gserviceaccount.com` | Runtime identity of both service and job; pipeline BigQuery/Vertex access |
| Service account `nba-sql-reader@fall26-ails-termproj-nba.iam.gserviceaccount.com` | Restricted identity used by generated chat SQL |
| BigQuery dataset `nba` | Existing data and recommendation tables; BigQuery location `US` |
| Live Layer 1 | 6,000 HCPs; `v2-thru-2026-06-29`; latest outcome week `2026-06-29` |
| Live consent schema | `email_consent` still exists in `features`, `uplift_train`, and `recommendations`; migration remains pending |

The service reports URL `https://nba-console-gk7oq7wdoq-uc.a.run.app`. The deployment script configures the project-number URL `https://nba-console-28648516269.us-central1.run.app` as its OAuth base URL; retain the existing OAuth configuration.

### Identities and access

Your Google login deploys resources and runs local verification scripts. Deployed containers run as `nba-pipeline`. Application login is a separate permission: Google OAuth plus `nba-allowed-emails`; Admin actions may also require membership in `nba-operator-emails`.

The project owner can grant the repository's teammate permissions with:

```bash
./13_grant_teammate_access.sh your-email@example.edu
```

This grants scoped deployment, build, scheduler, BigQuery, Vertex AI, logging, secret-metadata, source-bucket, and service-account act-as access. It does not grant IAM administration, secret-value access, or impersonation of `nba-sql-reader`.

**Owner involvement may still be required:** `./07_deploy.sh agent1` updates project/service-account IAM bindings in addition to deploying the job, so the teammate permissions alone may not let that entire command finish. Have the owner run that step or resolve the specific missing permission. Source deployment also requires the build service account to have the appropriate build permissions.

For local BigQuery writes, query-job permissions and dataset editing permissions are required. Local golden tests additionally need Vertex AI access and `roles/iam.serviceAccountTokenCreator` on `nba-sql-reader`; the teammate script deliberately does not grant the latter. The existing `12_setup_chat_sql.sh` documents that setup, but do not rerun infrastructure bootstrap scripts merely to update application code.

## Cloud rollout and live verification

**Deploy all Python consumers before removing the live consent column.** Both deployment targets bundle the SQL file, but deployment itself does not execute that SQL. Running the job, Trainer, Reset, or even **Preview** can rebuild feature tables. Avoid those actions until both targets are updated, and let any old in-flight workflow finish before migration.

### 1. Check the account and existing configuration

Run from the checkout containing this PR:

```bash
gcloud auth list
export NBA_PROJECT=fall26-ails-termproj-nba
export NBA_ACCOUNT=your-authorized-email@example.edu
```

Use `gcloud auth login` if your authorized account is not already signed in. Local scripts require Python with `pandas`, `numpy`, and `scikit-learn`; run scripts with `python3 -I` as documented in README.

Retrieve the existing OAuth client ID from the project owner or Cloud Run `nba-console` revision environment variable `OAUTH_CLIENT_ID`. It is a client ID, not the client secret. Keep the existing OAuth client and callback configuration.

Secrets are already stored in Secret Manager:

- `nba-oauth-client-secret`
- `nba-session-key`
- `nba-allowed-emails`
- Optional `nba-operator-emails`

The deployment script references these secrets; there is no need to download their values or recreate them. The public service relies on application Google sign-in; retain that configuration.

### 2. Deploy both consumers

```bash
export NBA_OAUTH_CLIENT_ID='existing-client-id.apps.googleusercontent.com'

./07_deploy.sh agent1
./07_deploy.sh console-public
```

The script stages selected files outside the repository, builds Python 3.12 containers through Cloud Build/Artifact Registry, and deploys them. Local Docker is not required. On macOS, console deployment runs the page smoke test first. The job deploy step leaves the weekly scheduler paused.

Confirm the new console revision is ready and receiving traffic, the job configuration has updated, and application sign-in still works. Save the prior service revision/job image identifiers for rollback before changing them. Keep old in-flight workflows from writing during the migration.

### 3. Refresh Layer 1 once, then publish Layer 2

Deploying application code does not regenerate existing recommendation rows. Perform one deliberate training refresh using the new feature list. Based on the inspected live version and outcome date:

```bash
MODEL_VERSION=v3-thru-2026-06-29 SKIP_EVAL=1 \
  python3 -I 03_baseline_uplift.py

python3 -I layer2.py
```

Recheck the live version/latest outcome week if deploying later and choose a new model version with the correct `thru-YYYY-MM-DD` cutoff. Do not use the bare baseline command without a cutoff-bearing version when expecting subsequent Gate 1 HOLD behavior.

These commands run locally using your Google login, retrain/rescore against live BigQuery, and replace the recommendation tables. This one-time migration training is intentional; future consent withdrawals should not invoke training. The new default numeric feature list has 30 columns; categorical features are appended separately.

### 4. Verify immediate consent enforcement before schema migration

In the deployed app, use Admin → **I. Consent withdrawal** on an HCP currently recommended email. This modifies one simulated source row, logs the original value for reset, and republishes Layer 2.

Expected:

- The HCP's email is blocked immediately, with another allowed channel or no contact depending on eligibility/budget.
- `demo.inject_consent_withdrawal()` returns a `layer2` summary.
- Recommendations freshness is `current` immediately.
- Layer 1 model version/scoring timestamps remain unchanged by injection.
- With no unrelated changes and a fresh model, a subsequent run gives Gate 1 **HOLD**, Gate 2 **SKIP**, verification **PASS**.

For a local freshness check:

```bash
python3 -I -c 'import sys; sys.path.insert(0, "."); import workflow; print(workflow.recs_freshness())'
```

### 5. Apply the feature-schema migration

Only after both updated Python targets are healthy:

```bash
bq --project_id=fall26-ails-termproj-nba --location=US \
  query --use_legacy_sql=false < 02_build_features.sql
```

This rebuilds the feature and training tables from existing raw data. It does not reload the course CSVs. There is no need to run `01_load_glucoren.sh`.

Run these queries in the BigQuery SQL editor:

```sql
SELECT table_name, column_name
FROM `fall26-ails-termproj-nba.nba.INFORMATION_SCHEMA.COLUMNS`
WHERE table_name IN ('features', 'uplift_train', 'recommendations')
  AND column_name = 'email_consent';
```

Expected: **zero rows** after both the Layer 1 rewrite and SQL migration. Consent must remain in `raw_hcp_segments`.

```sql
SELECT COUNT(*) AS invalid_email_contacts
FROM `fall26-ails-termproj-nba.nba.recommendations_final` r
LEFT JOIN `fall26-ails-termproj-nba.nba.raw_hcp_segments` s
  USING (hcp_id)
WHERE r.contact_flag
  AND r.final_channel = 'email'
  AND (s.email_consent IS NULL OR s.email_consent != 1);
```

Expected: **0** invalid email contacts.

### 6. Run end-to-end checks after migration

```bash
python3 -I workflow.py run --no-narrate
python3 -I test_golden.py
```

Expect Gate 1 HOLD, Gate 2 SKIP, verification PASS when no other inputs changed. Golden tests use live BigQuery/Gemini, incur API usage, and write `outputs/golden_results.json`; inspect FAIL/BLOCKED results rather than treating the process alone as proof.

Exercise the drift path with an earlier cutoff that leaves enough randomized outcomes:

```bash
python3 -I -c 'import sys; sys.path.insert(0, "."); import workflow; print(workflow.drift_check("2026-06-01"))'
```

Expect a valid drift result without a consent-column KeyError. The drift check fits temporary models for evaluation; it does not publish recommendations. If fewer than 500 new rows exist, choose an earlier cutoff.

Finally, verify execution through the actual deployed job:

```bash
gcloud run jobs execute nba-agent1 \
  --project=fall26-ails-termproj-nba \
  --region=us-central1 \
  --wait
```

Inspect Cloud Run execution logs and the workflow verification result. `agent1.py` treats both `done` and `attention` as a successful process exit, so execution success alone does not prove verification PASS. Leave `nba-agent1-weekly` paused.

### Cleanup and rollback considerations

- After testing, Admin → **Reset to production** restores logged consent changes and republishes Layer 2. It can also retrain the configured baseline model when the current version differs, so expect a model change after the intentional version bump.
- Do not rerun historical evaluation scripts `04_budgeted_eval.py` or `06_evaluation.py` against the migrated schema until their TODO consent masks are removed.
- Cloud Run supports routing traffic to an older revision, but old code expects the removed consent columns. Restore compatible feature/training/recommendation schemas before returning traffic or job execution to old code; rolling back only the container is insufficient after this migration.

## References

- Repository: `README.md` sections 8–9; `07_deploy.sh`; `13_grant_teammate_access.sh`; `12_setup_chat_sql.sh`; `workflow.py`; `agent1.py`.
- [Google: deploy Cloud Run services from source and required permissions](https://docs.cloud.google.com/run/docs/deploying-source-code)
- [Google: configure Cloud Run secrets](https://docs.cloud.google.com/run/docs/configuring/services/secrets)
- [Google: BigQuery IAM roles](https://docs.cloud.google.com/bigquery/docs/access-control)
- [Google: Cloud Run revision rollbacks and traffic migration](https://docs.cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration)
