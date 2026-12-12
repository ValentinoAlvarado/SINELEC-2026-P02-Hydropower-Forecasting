# COES candidate-series screening

Run after `notebooks/01_raw_bronze_silver.ipynb` has produced the Silver quality tables.

```powershell
python scripts/analyze_coes_series_readiness.py
```

Or open `notebooks/02_silver_gold.ipynb` and execute section 1 (series screening) with the P02 virtual environment.

Inputs under `data/processed/coes_interval_silver_2018_2026/`:
- `silver_coes_daily_quality.csv`
- `silver_coes_series_catalog.csv`
- `silver_coes_zero_runs_ge_threshold.csv`
- `silver_manifest.json`

Outputs under `data/processed/coes_series_screening_2018_2026/`:
- `coes_series_screening.csv`: one row per candidate series, with independent ranks for complete-day count, complete-day share, numeric interval coverage and positive-observation days.
- `coes_series_yearly_coverage.csv`: per-series annual coverage and quality diagnostics.
- `coes_series_review_queue.csv`: candidate series with at least one review flag.
- `coes_series_screening_manifest.json`: input/output hashes, counts, policy and limitations.

## Interpretation contract

- There is no composite score and no arbitrary minimum-history or completeness threshold. The output exposes dimensions for methodological review.
- A zero observation or a long zero run is not automatically invalid; it may be a real operating state.
- `complete_days` follows the existing Silver structural/numeric rule. A complete day can still contain negative numeric values flagged for review; inspect `negative_intervals` and the negative review share.
- Missing numeric cells, non-numeric text, non-finite values and absent timestamps are not conflated.
- Positive-observation dates are not official commercial-operation dates.
- Candidate labels and IDs are not a verified company/plant/unit/meter crosswalk.
- The daily date assignment and interval-end convention remain provisional.
- This analysis does not derive `generation_energy_mwh`, create Gold, or authorize training.
