# Project conventions

- Run Python scripts with `python3 -I`; local Python 3.8 is supported. Use postponed annotations when adding builtin generic type hints.
- Email consent belongs exclusively to Layer 2. Read it live from `nba.raw_hcp_segments`, never from training history or Layer 1 scores. Demo consent withdrawal computes and publishes Layer 2 immediately without feature refresh or retraining.
- Deploy the Python consent consumers before applying the SQL feature-schema change. `04_budgeted_eval.py` and `06_evaluation.py` retain historical consent masks marked TODO; remove those masks before rerunning against training tables without consent.
- Offline consent regression tests: `test_layer2_rules.py` and `test_consent_decoupling.py`. They mock external services; `test_golden.py` requires live BigQuery and Gemini.
- Put generated notes and plans in `.Codex/`; commit changes atomically and ask before pushing.
