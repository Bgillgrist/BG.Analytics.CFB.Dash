# Instagram Content Studio

Open **General → Instagram Content Studio** or append /studio to the dashboard URL. Visitors can preview and download rankings, team outlooks and matchups using public forecasts. Their generated graphics stay in the current session. No new secrets or write permissions are needed for this view.

The optional owner sign-in replaces the public generator with the full workspace at the same address. The worker and UI generate drafts only. No Instagram password or publishing token is needed.

## Local and hosted configuration

Install the dashboard requirements from the project root with Python 3.12. Use the existing database configuration for the public pages.

```sh
python -m pip install -r requirements.txt
streamlit run app/app.py
```

Use the host's secrets editor or the ignored local file `.streamlit/secrets.toml`. Configure a Google OpenID Connect web client and register the exact callback URI. For a deployed site change the origin to its HTTPS URL. Use a random cookie secret unique to this app, the provider client credentials and the owner's verified email. Keep all secrets out of Git.

```toml
[auth]
redirect_uri = "http://localhost:8501/oauth2callback"
cookie_secret = "<private random value>"
client_id = "<web client ID>"
client_secret = "<web client secret>"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"

[studio]
owner_email = "<owner email>"
# Optional. Defaults to NEON_DATABASE_URL when omitted.
database_url = "postgresql+psycopg://<studio connection>"
# Optional. Leave out to use TV overrides and TBD.
cfbd_api_key = "<CollegeFootballData API key>"
```

See [Streamlit authentication](https://docs.streamlit.io/develop/concepts/connections/authentication). Sign out and sign back in when the identity expires. A verified email and unexpired identity are both required. Test /studio signed out, with another account and with the owner. Only the owner should see the saved queue, settings, metrics and archives. Keep deployment logs private.

Use a private PostgreSQL role with read access to game_data, team_map, venue_map, team_advanced_season_stats, team_rating_runs, team_ratings, season_prediction_runs, season_predictions_full, game_prediction_runs and game_predictions_full in public. Use the same database for the worker and the admin page. The owner role needs its own bg_studio schema or permission to create it. The studio creates settings, drafts and jobs on first access. Avoid granting public roles access to that schema. Back up the database and monitor space used by PNG archives before increasing volume. There is no automatic deletion.

## Pilot

1. Open Generate and select a season containing successful prediction snapshots. Confirm model versions and dates. Week boundaries are Sunday midnight Eastern. The prior week is the last available successful preferred model snapshot within the preceding Sunday–Saturday window. A missing prior week yields dashes. Check for incomplete runs if generation pauses.
2. Enter exact dashboard team names and handles in Partners & TV. Add recurring rivalries and optional network overrides by game ID. [CFBD game media](https://github.com/CFBD/CFBSharp/blob/master/docs/GamesApi.md) is optional. Confirm actual networks and kickoff details before publishing. A missing broadcast displays TBD.
3. Generate one scheduled matchup. Compare both win probabilities, model spread, kickoff, neutral-site status and team logos against the dashboard. An abbreviation replaces an unavailable logo. Then inspect the four rankings slides and three team slides at phone size. Keep the first samples private until reviewed.
4. Use Calendar & rules to choose teams, game IDs, independent ranking cutoffs and Eastern posting preparation times. The preview is the full rule selection. A timed run filters it to due templates. A refresh prepares all matching templates. Manual requests work even with automation disabled.
5. Review queue offers PNGs, ordered ZIPs, editable captions and partner suggestions. Save Approved, post manually in Instagram, invite partners and mark Published. Older versions are available through the archive toggle. Edited captions are retained with their own version.
6. Enter Insights manually after seven days on Performance. Record follows, viewers, views, shares, saves and production minutes. Use dated account totals for net growth. Compare follows per 10,000 views separately from median viewers. After four weeks assess progress toward 486 monthly net additions and the 3–5 hour weekly budget. Start with a contact link for inbound partnerships and include partner placements only with agreement.

## Background generation

Deploy the dashboard repository with app/utils/forecast_defaults.py, app/assets/logo_color.PNG, the studio package, its fonts and the workflow. Set the GitHub Actions secret STUDIO_DATABASE_URL to the same studio connection and optionally CFBD_API_KEY. Set repository variable STUDIO_WORKER to enabled and enable automated drafts inside Calendar & rules. Test the Prepare Instagram drafts workflow manually. Scheduled checks run hourly at minute 17, subject to runner availability. Model updates are detected by polling, not a webhook. Calendar entries run once on the selected day at or after their hour. They do not catch up after midnight.

Run history records output and skipped drafts. Correct input problems and retry through Generate. The worker waits for successful source snapshots, skips backfills and reuses identical output within an edition. Changed output gets its own review version. Source timestamps can differ across models. Inspect them before approving. Pause from Calendar & rules or clear STUDIO_WORKER to stop future runs. Existing jobs may finish. Remove the studio owner setting and restart to hide the private section without deleting drafts.

## Verification

Run `python -m pytest -q tests/test_studio.py` for fixture-based tests or `python -m pytest -q` for the full dashboard suite. Tests use isolated storage and mocked owner state. They do not validate a live identity provider or publish content. Font attribution is in app/studio/fonts/LICENSE_DEJAVU.
