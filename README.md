# brawleyantone.net

Source for [brawleyantone.net](https://brawleyantone.net), my portfolio site,
and the AWS infrastructure behind it. The site is plain HTML; the interesting
parts are the pipeline that ships it and the small serverless data pipeline
that feeds its live weather card.

## Architecture

```
git push (main)
  ├─ Deploy site ─────────── GitHub Actions ─OIDC─▶ S3 (private) ─▶ CloudFront ─▶ visitors
  └─ Deploy weather Lambda ─ GitHub Actions ─OIDC─▶ Lambda (tests + smoke test)

every hour
  EventBridge Scheduler ─▶ Lambda ─▶ Open-Meteo API
                             ├─▶ DynamoDB  (one row per reading: history)
                             └─▶ S3 weather/latest.json  (current reading + last 24h)
                                    └─▶ CloudFront ─▶ weather card and 24-hour chart
```

- **Region:** everything lives in `us-east-2`, except the ACM certificate,
  which CloudFront requires in `us-east-1`.
- **No stored AWS keys:** both workflows assume `github-deploy-role` through
  GitHub's OIDC provider, and only from this repo's `production` environment.
- **Page views never touch the database.** The Lambda writes a small JSON file
  that CloudFront caches for 5 minutes.
- **Cost:** inside the AWS free tier apart from Route 53 (about $0.50/month).

## Repository layout

| Path | What it is |
| --- | --- |
| `site/` | The website. `index.html` is the whole page, styles and scripts included. |
| `lambda/weather_ingest/` | The hourly ingest Lambda (`handler.py`) and its tests. |
| `tf/` | Terraform for the Route 53 zone, ACM certificate and CloudFront distribution. |
| `tf/github-oidc/` | Terraform for the OIDC provider and the deploy role both workflows use. |
| `tf/weather/` | Terraform for the DynamoDB table, Lambda, IAM role and hourly schedule. |
| `.github/workflows/` | `deploy.yml` (site), `deploy-weather-lambda.yml` (Lambda), `pr-review.yml` (PR checks and AI review), `release.yml` (releases). |
| `scripts/pr_review/` | The PR review script (`review.py`) and its tests. |
| `scripts/data/` | `export_weather.py`: pulls DynamoDB readings and Open-Meteo archive data into `data/`. |
| `notebooks/` | `explore.ipynb` for analysing the exports, plus its `requirements.txt`. |
| `.gitleaks.toml` | gitleaks config: the default rules plus a short, commented allowlist. |
| `CHANGELOG.md` | What changed in each version. |

See [`tf/README.md`](tf/README.md) for the Terraform details.

## How changes ship

All changes go through a pull request into `main`:

1. Create a branch, for example `feature/...`, `fix/...` or `docs/...`.
2. Open a PR. **PR review** runs on it (see below), then merge.
3. On merge, the workflows run on their own:
   - **Deploy site** runs on every push to `main`. It syncs `site/` to S3 and
     invalidates the CloudFront cache, so changes are live in about a minute.
     It skips `weather/*`, because the Lambda owns those files.
   - **Deploy weather Lambda** runs when `lambda/weather_ingest/**` changes.
     It compiles the code, runs the unit tests, deploys, then invokes the
     function once and fails unless the result has `history_points` above 0.

Infrastructure changes (anything under `tf/`) are applied by hand with
`terraform plan` and `terraform apply` **before** merging code that depends on
them. For example, the Lambda's `dynamodb:Query` permission had to exist
before the 24-hour chart code shipped.

### PR review

Every pull request into `main` gets three jobs:

| Job | What it does | Fails the PR's checks? |
| --- | --- | --- |
| Tests and scanners | Runs all unit tests, then **gitleaks** on the PR's commits and **Checkov** on `tf/`. Checkov results are narrowed to Terraform resources the PR actually changed. | Yes, if a test fails or gitleaks finds a secret |
| Claude review | Sends the diff and the scanner findings (secret values removed) to Claude, which writes a ranked review: summary, issues with `file:line` and fixes, what looks good. | No, advisory |
| Post review comment | Posts that review as one comment on the PR, updated on each push. | No |

A failed check only blocks merging once branch protection on `main` requires
the **Tests and scanners** check (Settings → Branches).

The repo is public, so the workflow assumes anyone can open a PR:

- It uses the `pull_request` trigger, never `pull_request_target`, so runs
  from forks get no secrets and a read-only token.
- The Claude and comment jobs only run for branches in this repo.
- The job that holds the API key has a read-only token; the job that can
  write the comment never sees the key.
- The diff is treated as untrusted data in the prompt, and `@mentions` in the
  output are neutralised so the bot can't ping anyone.

Setup: an `ANTHROPIC_API_KEY` repository secret (with a monthly spend limit
set in the Anthropic console). The model defaults to `claude-sonnet-5-5`; set
the repository variable `AI_REVIEW_MODEL` to change it. Without the key, the
comment still posts with the scanner results.

If the comment says the AI review was unavailable, the reason in brackets
tells you why:

| Reason | Meaning | Fix |
| --- | --- | --- |
| `401` / `403` | The API key is wrong, revoked or out of credit | Replace the `ANTHROPIC_API_KEY` secret, check the spend limit |
| `429` / `529` | Rate limited or the API is overloaded | Push again later; it's transient |
| `no review text (stop_reason=max_tokens, ...)` | Claude's thinking used up the output budget | Raise `MAX_OUTPUT_TOKENS` in `review.py` |
| `TimeoutError` | The API took longer than 180 seconds | Push again; raise the timeout in `call_claude` if it repeats |

To allowlist a gitleaks false positive, add a narrow, commented entry to
`.gitleaks.toml`. Never allowlist a real secret: remove it, rotate it, and
rewrite the commits that added it.

## Monitoring

Two outside services watch the site, so an AWS-wide problem can't silence
the alerts:

| Check | Service | Catches | Alerts |
| --- | --- | --- | --- |
| Keyword `Brawley Antone` on `https://brawleyantone.net/` | UptimeRobot, every 5 min | Site down, DNS/TLS/CloudFront broken, wrong page served | Email + mobile app |
| Keyword `temperature_2m` on `/weather/latest.json` | UptimeRobot, every 5 min | Weather file missing or broken | Email + mobile app |
| Heartbeat from the Lambda, 1 h period + 30 min grace | healthchecks.io | A missed hourly run, or a run that failed | Email (+ phone) |

Public status page: <https://stats.uptimerobot.com/n1VtNtZBCI> (both
UptimeRobot monitors), linked from the site's Pipeline section and footer.

The Lambda pings its healthchecks.io URL after each successful run, and
`<url>/fail` when a run throws. A ping that fails is logged and ignored, so
monitoring can never break the pipeline. The URL comes from the Terraform
variable `heartbeat_url`. It's a secret, so it lives in the gitignored
`tf/weather/heartbeat.auto.tfvars`, never in `terraform.tfvars`.

## Releases and versioning

Versions follow [Semantic Versioning](https://semver.org/): MAJOR for breaking
changes, MINOR for new features, PATCH for fixes. Every version has a section
in [`CHANGELOG.md`](CHANGELOG.md).

To cut a release:

1. **Merge the PR on GitHub** (the green button, or `gh pr merge <number> --merge`).
   Pushing a branch or running `git pull` does not merge anything.
2. Update `main` and check that the merge arrived:
   ```powershell
   git checkout main
   git pull      # must list the PR's files; "Already up to date" means not merged yet
   ```
3. Make sure `CHANGELOG.md` has a `## [x.y.z] - YYYY-MM-DD` section for this version.
4. Tag and push:
   ```powershell
   git tag -a vX.Y.Z -m "Short summary"
   git push origin vX.Y.Z
   ```

If a tag went out before the merge, delete it and tag again after merging:

```powershell
git tag -d vX.Y.Z
git push origin --delete vX.Y.Z
```

Pushing the tag runs **Release**, which publishes a GitHub Release using that
version's notes from the changelog. It fails if the changelog has no section
for the tag. Releasing doesn't deploy anything; merging to `main` already did.

## Local development

### AWS credentials

No long-lived keys are kept on the laptop. Sign in with your console session:

```powershell
aws login                      # opens the browser, issues short-lived credentials
aws sts get-caller-identity    # should show account 300645427543
```

This needs AWS CLI 2.32.0 or later. Run `aws logout` when you're done, or let
the credentials expire. If a tool can't read these credentials, add a profile
to `~/.aws/config` that uses the CLI as a credential process:

```ini
[profile tf]
region = us-east-2
credential_process = aws configure export-credentials --profile default --format process
```

Then set `$env:AWS_PROFILE = "tf"` before running that tool.

### Tests

The Lambda tests run against moto's fake DynamoDB and S3, with the Open-Meteo
call stubbed, and the PR review tests stub the Claude API, so none of them
need AWS access, an API key or the network. This is the same command the
**PR review** workflow runs:

```powershell
pip install pytest boto3 "moto[dynamodb,s3]"
python -m pytest -q lambda/weather_ingest/tests scripts/pr_review/tests
```

### Previewing the site

The weather card reads `/weather/latest.json`, which only exists in the S3
bucket. To preview locally, put a sample file at `site/weather/latest.json`
(gitignored), then serve the folder:

```powershell
python -m http.server 8000 -d site
```

and open <http://localhost:8000>. A sample file looks like this, with
`history` holding up to 25 hourly points, oldest first:

```json
{
  "location": "tucson",
  "updated_utc": "2026-12-19T20:00Z",
  "current": { "temperature_2m": 71, "apparent_temperature": 67, "relative_humidity_2m": 14,
               "wind_speed_10m": 3, "wind_direction_10m": 0, "weather_code": 0, "is_day": 1 },
  "history": [ { "ts": "2026-12-18T20:00Z", "t": 69.8 }, { "ts": "2026-12-18T21:00Z", "t": 68.4 },
               { "ts": "2026-12-19T20:00Z", "t": 71.0 } ]
}
```

The chart hides itself with fewer than 3 points, and breaks the line across
gaps longer than 2 hours.

### Data exploration

Pull the data into a local, gitignored `data/` folder, then explore it in a
notebook. The export only reads from DynamoDB; it can't change anything.

```powershell
pip install -r notebooks/requirements.txt
aws login
python scripts/data/export_weather.py dynamodb   # every stored reading -> data/weather_hourly.csv/.parquet
python scripts/data/export_weather.py archive    # 2021-2025 from Open-Meteo -> data/archive_hourly.csv/.parquet
jupyter lab notebooks/explore.ipynb
```

Both exports share columns (`ts_utc`, `ts_phoenix`, the weather fields and
`source`), so they compare directly. The notebook covers data quality (coverage
and missed runs), the average day by hour, daily highs and lows against
2021–2025 normals, and this month against past years. To try it without AWS
access, set `WEATHER_SAMPLE=1` before starting Jupyter to use generated data.

Before committing the notebook, clear its outputs (Kernel → Restart Kernel and
Clear Outputs of All Cells) so no data lands in the public repo.

### Windows line endings

The repo stores files with LF endings and Windows checks them out as CRLF. If
`git status` shows many modified files with no real changes, that's the line
endings, not edits.

## Security notes

- The repo is public. Never commit secrets. In particular, `tf/weather/terraform.tfvars`
  is committed, so secret values go in `TF_VAR_*` environment variables or a
  gitignored `*.auto.tfvars` file.
- Terraform state (`*.tfstate`) is gitignored and lives only on the laptop.
  Back it up; losing it means re-importing resources.
- The deploy role can only write to the site bucket, invalidate this one
  distribution and update the weather Lambda.

## Credits

Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0).
