# COES SICOES meter HTML parser

The parser in scripts/parse_coes_sicoes_meter_html.py reads the preserved /lista HTML pages directly. No manual DevTools export or re-upload is required.

It requires exactly one table with 96 clock-labelled columns and date/measurement-point identity columns. It expands each source row to 96 interval records and retains company, central, unit and total-active-energy fields when present.

Interval cells are named raw_interval_value/raw_interval_text. The page's active-power filter and adjacent total-energy label do not prove whether interval cells are average MW, interval MWh, or another statistic. The parser performs no energy conversion and does not authorize training.

Run:
    python -c "from pathlib import Path; from scripts.parse_coes_sicoes_meter_html import parse_sicoes_meter_pages; import glob; df=parse_sicoes_meter_pages(sorted(glob.glob('data/raw/coes/sicoes_meter_list/*.html'))); df.to_csv('data/interim/coes/sicoes_meter_intervals_raw.csv', index=False)"

Tests use synthetic HTML solely to validate parser mechanics; those fixtures are not COES observations and must never enter model data.
