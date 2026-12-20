#!/usr/bin/env python3
"""Pull weather data into a local data/ folder for analysis.

Two sources, two subcommands:

  dynamodb  Every reading the hourly Lambda has stored in the weather-history
            table, via a read-only Query (your `aws login` credentials).
  archive   Past years of hourly Tucson weather from Open-Meteo's free archive
            API, for context and for the analytics page's "normals".

Both write CSV and Parquet with the same columns, so they line up in a notebook:
ts_utc, ts_phoenix, temperature_2m, apparent_temperature, relative_humidity_2m,
precipitation, weather_code, wind_speed_10m, wind_direction_10m, is_day, source.

data/ is gitignored: exports never get committed.

Examples:
  python scripts/data/export_weather.py dynamodb
  python scripts/data/export_weather.py archive --start 2021-01-01 --end 2025-12-31
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

FIELDS = [
    "temperature_2m", "apparent_temperature", "relative_humidity_2m", "precipitation",
    "weather_code", "wind_speed_10m", "wind_direction_10m", "is_day",
]
COLUMNS = ["ts_utc", "ts_phoenix", *FIELDS, "source"]
PHOENIX = timezone(timedelta(hours=-7))  # Arizona has no daylight saving time
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


# ------------------------------------------------------------------ helpers

def parse_ts(ts: str) -> datetime:
    """'2026-12-19T20:00Z' or '2026-12-19T20:00' (UTC) -> aware datetime."""
    return datetime.strptime(ts.rstrip("Z")[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)


def to_number(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def item_to_row(item: dict, source: str) -> dict | None:
    """One DynamoDB item (or archive hour) -> one flat row. None if it has no timestamp."""
    ts = item.get("ts")
    if not ts:
        return None
    t = parse_ts(ts)
    row = {
        "ts_utc": t.strftime("%Y-%m-%dT%H:%MZ"),
        "ts_phoenix": t.astimezone(PHOENIX).strftime("%Y-%m-%d %H:%M"),
        "source": source,
    }
    for f in FIELDS:
        row[f] = to_number(item.get(f))
    return row


def archive_to_rows(payload: dict) -> list[dict]:
    """Open-Meteo archive response (column arrays) -> rows."""
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    rows = []
    for i, ts in enumerate(times):
        item = {"ts": ts}
        for f in FIELDS:
            col = hourly.get(f)
            item[f] = col[i] if col and i < len(col) else None
        rows.append(item_to_row(item, "open-meteo-archive"))
    return [r for r in rows if r]


def write_outputs(rows: list[dict], out_dir: Path, name: str) -> list[Path]:
    """Write <name>.csv always, and <name>.parquet when pandas + pyarrow are installed."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: r["ts_utc"])
    written = []
    csv_path = out_dir / f"{name}.csv"
    import csv
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    written.append(csv_path)
    try:
        import pandas as pd
        pq = out_dir / f"{name}.parquet"
        pd.DataFrame(rows, columns=COLUMNS).to_parquet(pq, index=False)
        written.append(pq)
    except ImportError:
        print("note: install pandas + pyarrow to also get Parquet", file=sys.stderr)
    return written


# ---------------------------------------------------------------- dynamodb

def query_all(table, location: str, since: str | None = None) -> list[dict]:
    """Every item for one location (optionally ts >= since), following pagination.

    Small pages and a short pause keep this well inside the table's 1 RCU.
    """
    from boto3.dynamodb.conditions import Key
    cond = Key("location").eq(location)
    if since:
        cond = cond & Key("ts").gte(since)
    kwargs = {"KeyConditionExpression": cond, "Limit": 100}
    items = []
    while True:
        page = table.query(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        time.sleep(0.5)


def cmd_dynamodb(a) -> int:
    import boto3
    from botocore.config import Config
    cfg = Config(retries={"max_attempts": 8, "mode": "adaptive"})  # backs off if throttled
    table = boto3.resource("dynamodb", region_name=a.region, config=cfg).Table(a.table)
    items = query_all(table, a.location, a.since)
    rows = [r for r in (item_to_row(i, "dynamodb") for i in items) if r]
    paths = write_outputs(rows, Path(a.out_dir), "weather_hourly")
    span = f"{rows[0]['ts_utc']} to {rows[-1]['ts_utc']}" if rows else "no rows"
    print(f"{len(rows)} readings ({span}) -> " + ", ".join(str(p) for p in paths))
    return 0


# ----------------------------------------------------------------- archive

def year_ranges(start: date, end: date):
    """Split [start, end] into calendar-year chunks: one API request each."""
    y = start.year
    while y <= end.year:
        yield max(start, date(y, 1, 1)), min(end, date(y, 12, 31))
        y += 1


def fetch_archive(lat: str, lon: str, start: date, end: date) -> dict:
    params = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon,
        "start_date": start.isoformat(), "end_date": end.isoformat(),
        "hourly": ",".join(FIELDS),
        "temperature_unit": "fahrenheit", "wind_speed_unit": "mph",
        "precipitation_unit": "inch", "timezone": "GMT",
    })
    with urllib.request.urlopen(f"{ARCHIVE_URL}?{params}", timeout=60) as resp:
        return json.loads(resp.read())


def cmd_archive(a) -> int:
    start, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
    rows = []
    for s, e in year_ranges(start, end):
        print(f"fetching {s} .. {e}", file=sys.stderr)
        rows += archive_to_rows(fetch_archive(a.lat, a.lon, s, e))
        time.sleep(1)  # be polite to the free API
    paths = write_outputs(rows, Path(a.out_dir), "archive_hourly")
    print(f"{len(rows)} archive hours -> " + ", ".join(str(p) for p in paths))
    print("Weather data by Open-Meteo.com (CC BY 4.0)")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Pull weather data into data/ for analysis.")
    p.add_argument("--out-dir", default="data")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dynamodb", help="export the weather-history table (read-only)")
    d.add_argument("--table", default="weather-history")
    d.add_argument("--location", default="tucson")
    d.add_argument("--region", default="us-east-2")
    d.add_argument("--since", help="only readings at or after this ts, e.g. 2026-12-15T00:00Z")
    r = sub.add_parser("archive", help="download past years from Open-Meteo's archive")
    r.add_argument("--start", default="2021-01-01")
    r.add_argument("--end", default="2025-12-31")
    r.add_argument("--lat", default="32.2226")
    r.add_argument("--lon", default="-110.9747")
    a = p.parse_args(argv)
    return {"dynamodb": cmd_dynamodb, "archive": cmd_archive}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
