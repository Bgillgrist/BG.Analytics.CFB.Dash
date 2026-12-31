# Neon and nightly ETL audit

December 31, 2026

**Review decision:** Put `public.fpi_ratings` first on the retirement list, after checking current production dependencies and disabling its loader. Keep `public.game_predictions` until its dashboard fallbacks are retired and any unique forecasts are preserved. Keep the complete prediction snapshot history and its upstream model inputs.

## Evidence and limits

The review covers the dashboard at `ee52965`, the local `BG.Analytics.CFB` checkout at `3c967c0` (November 2, 2026), and the mobile app at `fbe4d75`. It includes dynamic dashboard lookups, the betting package, the separate Studio workflow, and manual imports. Read-only queries on the Neon `main` branch and its sole database, `neondb`, found 30 application tables, all in `public`, totaling 437.1 MiB including indexes and TOAST. The catalog returned 18 foreign-key dependency entries and no views or user triggers. No inbound foreign keys were found for either retirement candidate. The separately configurable Studio database and external clients were outside the live catalog check. The current GitHub workflow and run logs still could not be fetched. Live run metadata confirms the active Ridge publisher and its linked downstream outputs.

Prior project records identify a December 13 Ridge deployment and backfill in [run 49173699211](https://github.com/Bgillgrist/BG.Analytics.CFB/actions/runs/49173699211) and [run 49175526171](https://github.com/Bgillgrist/BG.Analytics.CFB/actions/runs/49175526171). They report 5,448 completed games from 2021–2026 and 40 dated upcoming games at the time. Use those counts as reconciliation leads. The December dashboard selects `BG.2027.Ridge`, while the November ETL checkout trains XGBoost. Start any implementation from the current production commit and verify the actual scheduled scorer and derived jobs in GitHub Actions.

## Retirement and hold list

| Table | Decision | Evidence and release condition |
| --- | --- | --- |
| `public.fpi_ratings` | First archive-and-drop candidate, 4.05 MiB | The live table holds 16,422 rows across 119 pull dates from August 31 through December 30, 2026. The reviewed dashboard, mobile app, betting package, and prediction jobs have no runtime reader. The observed index scans can include the collector's own checks and do not identify readers. Check deployed code and external consumers, disable the producer, and export the dated series before retiring the table. |
| `public.game_predictions` | Retire after archiving and migrating the dashboard fallback, 0.55 MiB | Schedule Analysis, Team Rankings, and Single-Team Projections still probe this table when the full table or its game ID column is unavailable. All 779 legacy 2026 rows have a matching game, model label, home spread, home win probability, and total in the full table. All 934 legacy 2025 games are present, but none with the original `preds_2026` label. Only five have an exact match on spread, both win probabilities, and total across any model label. Archive the original values and labels for all 934 rows before migrating the readers. The local snapshot publisher imports model functions from the older writer module, so verify its callers before retiring the module. |
| `public.team_recruiting_rankings`, `public.team_returning_production` | Keep pending deployed-code review | Both remain explicit SQL reads in the local ranking projection job and the local XGBoost feature loader. Even if the live Ridge scorer omits them, ranking projections and the legacy scoring path can still depend on them. Both also have manual import workflows. |
| Remaining 28 live tables | Keep | Each has a dashboard, model, ETL, or betting-package dependency in the reviewed code. The two largest, `betting_classifications` and `betting_model_bundles`, account for 246.6 MiB together. If footprint becomes a priority, test compressing historical payloads or moving research-only runs to queryable archives with a reader migration. The latest stored betting analysis runs are from September 16, 2026. |

## Live forecast checks

- `game_predictions_full` holds 115,022 rows across 725 runs with detail and seasons 2021–2026. The Ridge backfill contains 5,448 games across those seasons, including legacy FCS predictions linked to Ridge runs. All have a stored spread and win probability.
- Neon shows 18 successful Ridge runs labeled nightly. The latest recorded completion was December 30, 2026 at 2:52 p.m. Eastern. Its exact game run ID is linked to successful team ratings and ranking projections, and that ranking run is linked to a successful season simulation.
- All 10 future, uncompleted FBS/FBS or FBS/FCS games with a scheduled kickoff had an eligible saved Ridge forecast at audit time.

## Protected inventory from the repositories

| Role | Relations | Why keep |
| --- | --- | --- |
| Forecast history | `game_prediction_runs`, `game_predictions_full` | Preserve original spreads, win probabilities, legacy model versions, run IDs, and nightly/manual/backfill provenance. Keep historical live forecasts distinct from historical research backfills. |
| Derived history | `team_rating_runs`, `team_ratings`, `ranking_projection_runs`, `ranking_projections_full`, `season_prediction_runs`, `season_predictions_full` | Rankings, Team Outlook, season/playoff odds, and Studio. Downstream jobs store lineage to upstream runs. |
| Games and advanced metrics | `game_data`, `team_advanced_game_stats`, `team_advanced_season_stats` | Main dashboard, mobile rankings, Model Builder, grading, visualizations, and model or projection inputs. Preserve the full training window as well as the seasons shown in the app. |
| Reference and source data | `team_map`, `venue_map`, `rankings`, `team_talent_composite`, `teamrankings_predictive_ratings`, `teamrankings_team_map`, `transfer_portal` | Team branding, venues, poll history, talent/ratings, source team-name matching, and Transfer Portal and Preseason Outlook. |
| Betting | `betting_odds`, `betting_model_bundles`, `betting_analysis_runs`, `betting_run_games`, `betting_odds_snapshots`, `betting_classifications`, `betting_validation_cache`, `betting_outcome_audit` | Sportsbook comparison, legacy betting results, and the betting package's stored runs and grading. The Ridge default does not remove the other betting paths. |
| Studio | `bg_studio.settings`, `bg_studio.drafts`, `bg_studio.jobs` | Studio configuration, saved drafts, and job history. Verify the separately configurable Studio connection during the live review. |

Unqualified table names above use the `public` schema. Preserve the verified Ridge scorer, ordered feature list, training and calibration code or artifacts, dependency versions, missing-value handling, and legacy FCS scoring path alongside the stored snapshots. Preserve the distinction between score/margin forecasts and totals offered by legacy models.

## Proposed data and workflow organization

1. **Start with one owner per table.** Keep the current table names during the ETL cutover. Record each relation's owner, row grain, natural key, refresh trigger, retention, and readers in a manifest. Put schema changes under versioned SQL migrations. Once the jobs are stable, move tables into domains such as `core`, `forecast`, and `betting` only where that improves ownership. Retain `bg_studio`. Move writers and readers in stages and use compatibility views for validated reads while old consumers migrate.
2. **Split the workflow by dependency.** Keep one main nightly workflow with an explicit chain: required source refresh, Ridge publication, then team ratings and ranking projections using the exact resolved game run ID. Run season/CFP projections once the ranking run has succeeded, passing its exact run ID. If a publisher records a duplicate, pass the successful run it references. Give transfers and other independent collectors their own job or cadence so an unrelated upstream error cannot halt the forecast. Keep Studio's separately scheduled worker and its timestamp-based reads in the cutover tests.
3. **Separate routine refresh from backfill and imports.** Put past-season updates and model backfills behind an explicit manual workflow. Validate the target season centrally. Maintain annual talent and reference imports on preseason or manual schedules. Set a per-season concurrency guard shared by scheduled and manual runs to prevent overlapping writes, and keep forecast runs append-only.
4. **Avoid refreshing settled history every night.** The November odds collector loops weeks 1–20 for both regular season and postseason, up to 40 requests before retries. Verify the deployed collector first, then scope recurring pulls to weeks with upcoming games and a short correction window. Keep prior odds and allow targeted historical repair. For games, stats, and polls, stage and validate the feed before merging changes by its verified key. Reconcile source deletions only when a feed is confirmed complete for that scope. Refresh the portal in the windows and on the cadence the dashboard needs.
5. **Make freshness and usage visible.** Record source request counts, returned and written rows, timestamps, model version, and upstream run IDs in a shared run summary. Alert when upcoming eligible games lack forecasts or required input data is stale. Compare request usage with the project's 4,000 monthly request target, including manual jobs and retries. Keep existing fault handling, improve retry idempotency, and prevent partial refreshes from replacing the last complete result set.

## Cutover checks

1. Run the companion read-only inventory against the production database and any separately configured Studio database. Compare the inventory against deployed GitHub workflows, Streamlit deployments, migration history, and any other active database consumers. Confirm foreign keys, views, triggers, scheduled jobs, and application-side SQL. Scan counts are advisory and only represent activity since the applicable statistics reset.
2. Rehearse the ETL and retirements on an isolated Neon branch with a verified restore path. Capture a baseline by season, model version, run type, run ID, and game ID. Compare row counts and forecast values, including historic 2021–2026 forecasts, unplayed games, and FCS fallbacks. Verify home/away probabilities sum to one, spreads have opposite signs, and historical research rows remain separate from stored pregame forecasts.
3. Compare the production and branch outcomes for Schedule Analysis and its pick’em export, Team Rankings, Team Outlook, Predictions, Predictive Performance, Model Builder, Best Bets and Betting History, the Transfer Portal, the report card and visualization pages, Studio, and mobile. Rehearse retrying the same run and recovering from a failed required source step.
4. Stop the approved retirement candidate's writer, export its rows and schema, and verify the restore. Observe an ordinary nightly cycle and the relevant dashboard features. Apply an individually reviewed restrictive drop from a migration after the rehearsals pass.

## Live table inventory

Sizes are PostgreSQL relation sizes, including indexes and TOAST.

| Table in `public` | MiB | Decision |
| --- | ---: | --- |
| `betting_analysis_runs` | 0.18 | Keep |
| `betting_classifications` | 167.50 | Keep |
| `betting_model_bundles` | 79.06 | Keep |
| `betting_odds` | 6.19 | Keep |
| `betting_odds_snapshots` | 5.53 | Keep |
| `betting_outcome_audit` | 0.68 | Keep |
| `betting_run_games` | 1.62 | Keep |
| `betting_validation_cache` | 3.90 | Keep |
| `fpi_ratings` | 4.05 | First retirement candidate |
| `game_data` | 11.88 | Keep |
| `game_prediction_runs` | 0.59 | Keep |
| `game_predictions` | 0.55 | Retire after historical archive and fallback migration |
| `game_predictions_full` | 42.00 | Keep |
| `ranking_projection_runs` | 0.20 | Keep |
| `ranking_projections_full` | 15.94 | Keep |
| `rankings` | 4.10 | Keep |
| `season_prediction_runs` | 0.44 | Keep |
| `season_predictions_full` | 17.27 | Keep |
| `team_advanced_game_stats` | 18.48 | Keep |
| `team_advanced_season_stats` | 1.48 | Keep |
| `team_map` | 0.32 | Keep |
| `team_rating_runs` | 0.30 | Keep |
| `team_ratings` | 13.72 | Keep |
| `team_recruiting_rankings` | 0.30 | Keep |
| `team_returning_production` | 0.34 | Keep |
| `team_talent_composite` | 0.37 | Keep |
| `teamrankings_predictive_ratings` | 38.48 | Keep |
| `teamrankings_team_map` | 0.13 | Keep |
| `transfer_portal` | 1.14 | Keep |
| `venue_map` | 0.36 | Keep |
