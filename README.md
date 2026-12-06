# Data_Engineering_NBA

Team project: data engineering pipeline for NBA fantasy basketball analysis.

## Injury report pipeline (Milestone 2)

The NBA injury report pipeline lives in [`injury_reports/`](injury_reports/). It downloads and preserves NBA PDF reports, extracts and cleans injury rows, checks data quality, and can load results into PostgreSQL. Source PDFs and generated CSVs are under [`data/`](data/).

Run from the repository root:

```bash
python3 -m venv .venv
.venv/bin/pip install -r injury_reports/requirements.txt
.venv/bin/python injury_reports/injury_pipeline.py --start 2026-11-16 --end 2026-11-22
```

See [`injury_reports/MILESTONE_2_INJURY_REPORT.md`](injury_reports/MILESTONE_2_INJURY_REPORT.md) for results, methodology, PostgreSQL import instructions, and the video script. The script can run checks with `python -m unittest discover -s injury_reports/tests -v`.
