# Serving feature layer

Developed by Shawn Lin; executed and verified by Zipu Wang.

## Prerequisite

Restore the combined database backup from Release `data-v1.0`.
That backup contains the base integration but does not include
the additional feature objects created by this script.

## Run

The repository version of `serving_features.sql` contains
PSQL commands and can run in pgAdmin's PSQL Tool.

To run it in pgAdmin's Query Tool instead:

1. Connect to the restored combined database.
2. Open serving_features.sql.
3. Remove these two PSQL-specific lines:
   - \set ON_ERROR_STOP on
   - \pset pager off
4. Execute the complete remaining script.

The script recreates the two feature objects.
It does not rebuild the raw, clean or integration schemas.

## Verified output

Executed on nba_project_zipu on December 6, 2026:

| Object | Type | Rows |
|---|---|---:|
| serving.player_game_features | Materialized view | 41,485 |
| serving.prop_line_features | View | 133,014 |

See DATA_DICTIONARY.md for feature definitions.

## Refresh after source updates

```sql
REFRESH MATERIALIZED VIEW serving.player_game_features;
```

Changing a feature formula requires rebuilding the objects
with the edited SQL script, rather than only refreshing.

Q3 backtesting and loading its result tables are separate steps.
