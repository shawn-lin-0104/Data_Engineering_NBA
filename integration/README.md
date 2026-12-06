# Combined NBA data: integration pipeline

Integration owner: Zipu Wang.

This directory documents the integration of the teammates' delivered Kaggle NBA
statistics, official injury-report CSVs, and Odds API CSV exports into PostgreSQL.
These are the scripts used for the combined database, before the separate
analysis features and backtests developed by teammates.

## Use the completed database

Download `nba_combined_v1.backup` from the
[Combined Database v1.0 release](https://github.com/shawn-lin-0104/Data_Engineering_NBA/releases/tag/data-v1.0).
Use pgAdmin Restore with pg_restore 18 or newer, a new empty target database,
and original Owner and Privileges excluded. The backup already includes the
raw, clean, integration and serving layers. Restore logs should be checked for
errors before using the data.

Restoring this backup is sufficient to query the completed integration: do not
rerun the import or rebuild scripts just to inspect the data. After restoring,
run `10_demo_queries.sql` in pgAdmin Query Tool to check the data.

The backup does not include the teammates' subsequent `serving_features.sql`
materialized view or Q3 backtest results. Those are separate analysis steps.
The backup was uploaded successfully; this documentation does not claim that
a fresh restore has already been tested.

## Files

| File | Purpose |
|---|---|
| `05_import_injuries.sql` | Load the received raw and cleaned injury CSVs |
| `06_import_odds.py` | Load the received odds CSVs, quality log and optional excluded rows |
| `07_check_integration.sql` | Inspect matching and source-field differences using temporary objects; intentionally ends with ROLLBACK |
| `08_build_integration.sql` | Persist game/player mappings and serving views |
| `09_restore_injury_history.py` | Reconstruct earlier injury snapshots and build time-aware injury joins |
| `10_demo_queries.sql` | Read-only verification queries for the completed integration |
| `NBA_Integration_Handoff.md` | Historical verified counts, source coverage, matching rules and limitations |
| `requirements.txt` | Python dependency for steps 06 and 09 |

## Reproduce from source inputs

These are environment-specific reproduction scripts, not a second installation
step after restoring the completed backup. Before step 05, the Kaggle raw and
clean tables must already have been created using Shawn's steps 01-04. Those
source-processing scripts and original CSVs are not included in this directory.
The separate injury and odds pipelines in this repository document the source
processing; their current outputs should not be assumed identical to the
historical exports used for this database snapshot.

Use the delivered injury CSVs (`injury_reports_raw.csv` and
`injury_reports_clean.csv`) and the delivered odds CSVs
(`games_2025-26_2026-27.csv`, `prop_lines_2025-26_2026-27.csv`,
`quality_log.csv`, and optional `excluded_rows.csv`).

1. Review `NBA_Integration_Handoff.md` and the existing target schema first.
2. Install dependencies from the repository root on Windows:

   ```powershell
   py -m pip install -r .\integration\requirements.txt
   ```

3. Adapt the scripts' explicit database checks and connection settings if
   reproducing into a differently named database. The original target is
   `nba_project_zipu`; steps 05, 06, 08 and 09 enforce or use that name.
4. Edit the Windows CSV paths in `05_import_injuries.sql` to match the local
   source files. Steps 06 and 09 receive the CSV folder as an argument.
5. Run steps in order: **05 -> 06 -> 07 -> 08 -> 09**. Step 07 is diagnostic
   and intentionally rolls back its temporary work.
6. Run `10_demo_queries.sql` and review the produced checks and logs.

Steps 05, 07 and 08 contain psql backslash commands and must run with psql or
pgAdmin's PSQL Tool. Step 10 contains ordinary SQL and can run in Query Tool.

Python invocation examples from the repository root (replace both placeholders):

```powershell
py .\integration\06_import_odds.py "PATH_TO_ODDS_CSV_FOLDER" --host "YOUR_DATABASE_HOST"
py .\integration\09_restore_injury_history.py "PATH_TO_INJURY_CSV_FOLDER" --host "YOUR_DATABASE_HOST"
```

Passwords are requested privately by the Python scripts; step 06 also accepts
`PGPASSWORD`. Do not commit passwords, API keys or credential-bearing `.env` files.

### Rebuild order matters

- Shawn's `03_clean.sql` rebuilds the whole `clean` schema. It belongs before
  injury and odds imports, not after integration.
- Step 08 resets the serving definitions. If rerunning step 08, run step 09
  afterward to restore the history-based injury joins.
- Run from-source reproduction in a separate working database rather than
  rebuilding a shared analysis database casually.

## Verified snapshot and limitations

The handoff records verification from November 23, 2026, including 41,485
player-game context rows, 138,040 source prop records, 133,014 conservative
points-evaluation records and 3,724 reconstructed injury-history records.
These are historical checks, not newly measured values from a live database.
Prop records include multiple bookmakers and are not independent player-games.

The delivered prop market is points only. Injury coverage is limited and a
missing report does not mean the player is healthy. Unresolved identities and
start-time conflicts remain explicitly flagged. See the handoff for details.
