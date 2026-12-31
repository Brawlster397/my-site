# Changelog

All notable changes to this project are recorded here. Versions follow
[Semantic Versioning](https://semver.org/): MAJOR for breaking changes,
MINOR for new features, PATCH for fixes.

Pushing a tag like `v1.1.0` publishes a GitHub Release with that version's
notes from this file (see `.github/workflows/release.yml`).

## [1.4.0] - 2026-12-19

### Added
- `scripts/data/export_weather.py`: exports every stored reading from the
  `weather-history` table (read-only Query, gentle on 1 RCU) and past years from
  Open-Meteo's archive API into a gitignored `data/` folder, as CSV and Parquet
  with matching columns and Phoenix local time.
- `notebooks/explore.ipynb`: data quality (coverage and gaps), the average day
  by hour, daily highs and lows against 2021–2025 normals, and this month
  against past years. Runs on generated data with `WEATHER_SAMPLE=1`.
- 9 tests for the export, including a moto-backed Query with pagination; the
  PR review workflow runs them.
- README: a Data exploration section.

### Changed
- README: release steps now start with merging the PR and checking that
  `git pull` shows it, plus how to fix a tag pushed too early.
- README: the test command covers the PR review tests too, and the PR review
  section has a troubleshooting table for "AI review unavailable" reasons.

## [1.3.1] - 2026-12-19

### Fixed
- The Claude review came back empty on its first run (PR #7). Current Claude
  models think by default, and thinking tokens count toward `max_tokens`, so
  the old 1,500-token cap was spent before any review text was written. The
  cap is now 8,000 tokens.
- When the API returns no review text, the comment now says why
  (`stop_reason` and block types) instead of a bare `RuntimeError`.

### Changed (from the bot's own review of this fix)
- Only an `EmptyReviewError` raised by the script itself has its message
  posted. Any other error shows just its type, and API-supplied values are
  reduced to short lowercase labels before they reach the public comment.
- A malformed response (such as a block with `"type": null`) degrades to a
  scanner-only comment instead of crashing the step.
- A review that hits the output limit is posted with a "cut off" note.
- The API timeout is now 180 seconds, to fit longer generations.

## [1.3.0] - 2026-12-19

### Added
- **PR review** workflow (`.github/workflows/pr-review.yml`) on every pull
  request into `main`:
  - Runs all unit tests, gitleaks on the PR's commits, and Checkov on `tf/`
    (pinned versions, gitleaks download checksum-verified).
  - Claude reviews the diff together with the scanner findings and posts one
    advisory comment, updated on each push.
  - Fails only on test failures or a committed secret.
- `scripts/pr_review/review.py` with 16 tests: strips secret values from
  gitleaks output, narrows Checkov findings to resources the PR changed,
  neutralises `@mentions` in AI output, and still comments if the API call fails.
- `.gitleaks.toml`: default rules plus an allowlist for the CloudFront origin
  access control ID in `tf/generated.tf`, a false positive in the history.
- README: a PR review section covering the jobs, the security model and setup.

### Changed
- The site's roadmap lists AI-assisted PR review as done.

## [1.2.1] - 2026-12-19

### Added
- Links to the public UptimeRobot status page
  (https://stats.uptimerobot.com/n1VtNtZBCI) in the site's Pipeline section,
  roadmap and footer, and in `README.md`.

## [1.2.0] - 2026-12-19

### Added
- Heartbeat monitoring: the weather Lambda pings a healthchecks.io URL after
  each successful run and `<url>/fail` when a run throws, so a missed or
  failing hour sends an alert from outside AWS. A failed ping never fails the run.
- The `heartbeat_url` Terraform variable (sensitive, empty by default), kept in
  a gitignored `*.auto.tfvars` file and passed to the Lambda as `HEARTBEAT_URL`.
- UptimeRobot keyword monitors on the home page and `weather/latest.json`.
- Tests for the heartbeat: success ping, failure ping, a ping that errors, and
  no URL set.
- A Monitoring section in `README.md`.

## [1.1.0] - 2026-12-19

### Added
- 24-hour temperature chart on the weather card, drawn as inline SVG from a
  new `history` array in `weather/latest.json`. Gaps over 2 hours break the
  line, and the chart hides itself when there are fewer than 3 points.
- The weather Lambda queries the last 24 hours from DynamoDB and reports
  `history_points`. If the query fails, `latest.json` is still written.
- Unit tests for the Lambda (pytest + moto) that run in CI before deploy.
- The post-deploy smoke test fails if the Lambda returns no history.
- `CHANGELOG.md` and a release workflow that publishes GitHub Releases from tags.
- A root `README.md` covering the architecture, how changes ship, releases,
  local development (`aws login`, tests, previewing the site) and security notes.

### Changed
- The weather Lambda's IAM policy allows `dynamodb:Query` on its table
  (`tf/weather/main.tf`).
- The site's Pipeline section describes the current OIDC deploy role instead
  of the old IAM user and stored access keys, and its roadmap shows what's done.
- `tf/README.md` rewritten to cover all three Terraform folders and to use
  `aws login` instead of access keys.

### Removed
- The old `github-deploy` IAM user's access key, the unused AWS secrets in
  GitHub, and the leftover WAF web ACL (done in AWS and GitHub, not in code).

## [1.0.0] - 2026-12-17

First tagged version, covering everything built before versioning started.

### Added
- Portfolio site deployed on every push to `main`: GitHub Actions syncs
  `site/` to a private S3 bucket behind CloudFront and invalidates the cache.
- Terraform for the Route 53 zone, ACM certificate and CloudFront distribution
  for brawleyantone.net.
- Hourly weather pipeline: EventBridge Scheduler, Lambda, DynamoDB history and
  `weather/latest.json`, all in Terraform, plus a live weather card on the site.

### Changed
- GitHub Actions authenticates to AWS with an OIDC role instead of stored
  access keys.
- WAF web ACL detached from the CloudFront distribution.
- Experience section updated (Caterpillar role end date).

[1.4.0]: https://github.com/Brawlster397/my-site/compare/v1.3.1...v1.4.0
[1.3.1]: https://github.com/Brawlster397/my-site/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/Brawlster397/my-site/compare/v1.2.1...v1.3.0
[1.2.1]: https://github.com/Brawlster397/my-site/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/Brawlster397/my-site/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/Brawlster397/my-site/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Brawlster397/my-site/releases/tag/v1.0.0
