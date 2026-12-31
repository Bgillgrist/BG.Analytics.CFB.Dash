# CFP weekly rankings, 2014–2026

As of November 3, 2026 (America/New_York). Includes all 73 published CFP selection committee top-25 releases, totaling 1,825 team observations. The first release is October 28, 2014; the latest is November 3, 2026. Seasons 2014–2025 include Selection Day finals. The 2026 season contains only its first release to date. CFP rankings end on Selection Day; no postseason CFP committee poll is implied.

## Files

- cfp_rankings_2014_2026.csv / .json: one row per ranked team per release, sorted by season, release, rank.
- cfp_releases_2014_2026.csv / .json: one row per release, with source metadata.
- cfp_rankings_2014_2026.xlsx: filterable Excel copy with Rankings, Releases, and Definitions sheets.
- source_data/: unmodified official API responses for each season.

## Definitions

- season: football season year, not the following championship game's year.
- week: CFP release number within the season, starting at 1. This is NOT a regular-season game-week number. 2014 has seven releases, 2020 has five, 2015–2019 and 2021–2025 have six, and 2026 has one so far.
- release_date: actual announcement date, ISO YYYY-MM-DD.
- source_week: unchanged numeric week label from the official API. Its convention varies by season (for example, 2014 begins at 10, 2015 at 9, and 2026 at 1). Use season + week or release_date to identify releases consistently.
- is_final: true only for the season's Selection Day ranking. The latest 2026 ranking is not final.
- rank: CFP committee rank, 1 through 25. This is not a playoff bracket seed.
- team: school name with a small explicit alias normalization: Mississippi → Ole Miss, Southern California → USC, Miami (Fla.) / Miami (FL) → Miami, Central Florida → UCF. No other team-name rewriting is applied.
- team_source: exact team name in the API.
- wins / losses / ties: parsed record at ranking release, with ties zero when absent.
- record: source win-loss record, retained as text.
- source_release_id: official API release identifier.
- source_release_date: original API release date, before any documented correction.
- source_url: exact official API URL for that season.
- correction_source_url: supporting official page for a corrected date; blank otherwise.

## Sources and correction

Official rankings: https://collegefootballplayoff.com/rankings
API: https://collegefootballplayoff.com/api/v2/rankings?year=2014 (substitute season).
Latest dated release: https://collegefootballplayoff.com/news/2026/11/3/rankings
The API dates the 2016 Selection Day final December 6. This dataset uses December 4, confirmed by the official historical table: https://collegefootballplayoff.com/sports/2021/9/7/wk-x-wk-rankings-2016 . The original API date remains in source_release_date and the raw response.

## Validation

Checked expected release counts by season, 25 unique teams and ranks 1–25 in every release, unique season/week/rank keys, valid numeric records, chronological dates, Tuesday interim / Sunday final release dates, and no release after November 3, 2026. The total agrees with the official November 3 release's statement that it is the 73rd edition. The latest top 25 was checked against that dated release. Historical ranks are taken from the official API; they were not independently reconciled against every historical news release.
