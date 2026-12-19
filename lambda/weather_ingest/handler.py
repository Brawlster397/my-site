"""Hourly weather ingest: Open-Meteo -> DynamoDB (history) + S3 (latest.json).

latest.json also carries the last 24 hours of temperatures, read back from
DynamoDB, so the site can draw a chart without ever calling the database.

If HEARTBEAT_URL is set (a healthchecks.io ping URL), each successful run pings
it and each failed run pings HEARTBEAT_URL/fail, so a missed or failing hour
raises an alert from outside AWS.

Triggered by EventBridge Scheduler. Uses only the Python standard library plus
boto3, which is already included in the Lambda Python runtime, so the deploy
zip is just this one file.
"""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

TABLE_NAME = os.environ["TABLE_NAME"]
SITE_BUCKET = os.environ["SITE_BUCKET"]
LATEST_KEY = os.environ.get("LATEST_KEY", "weather/latest.json")
LOCATION = os.environ.get("LOCATION_NAME", "tucson")
LATITUDE = os.environ.get("LATITUDE", "32.2226")
LONGITUDE = os.environ.get("LONGITUDE", "-110.9747")
HISTORY_HOURS = int(os.environ.get("HISTORY_HOURS", "24"))
HEARTBEAT_URL = os.environ.get("HEARTBEAT_URL", "").strip()

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
FIELDS = [
    "temperature_2m",
    "apparent_temperature",
    "relative_humidity_2m",
    "precipitation",
    "weather_code",
    "wind_speed_10m",
    "wind_direction_10m",
    "is_day",
]

# Created once per container and reused across invocations.
table = boto3.resource("dynamodb").Table(TABLE_NAME)
s3 = boto3.client("s3")


def fetch_current() -> dict:
    """Call Open-Meteo for current conditions. Times come back in UTC."""
    params = urllib.parse.urlencode({
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "current": ",".join(FIELDS),
        "temperature_unit": "fahrenheit",
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "GMT",
    })
    with urllib.request.urlopen(f"{OPEN_METEO_URL}?{params}", timeout=10) as resp:
        # DynamoDB rejects Python floats, so parse numbers as Decimal.
        return json.loads(resp.read(), parse_float=Decimal)


def to_json_safe(value):
    """json.dumps can't handle Decimal; convert back to int/float for the website."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(f"Not JSON serializable: {type(value).__name__}")


def fetch_history(since: str) -> list:
    """Readings with ts >= since for this location, as stored in DynamoDB.

    `location` is a DynamoDB reserved word, which the Key() helper handles by
    generating expression attribute names for us. Only ts and temperature are
    read, and the loop follows pagination even though 24 rows fit in one page.
    """
    items, kwargs = [], {
        "KeyConditionExpression": Key("location").eq(LOCATION) & Key("ts").gte(since),
        # Placeholders keep the projection safe from DynamoDB reserved words.
        "ProjectionExpression": "#p_ts, #p_t",
        "ExpressionAttributeNames": {"#p_ts": "ts", "#p_t": "temperature_2m"},
    }
    while True:
        page = table.query(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def build_history(items, current_ts=None, current_temp=None) -> list:
    """Turn raw items into the chart series: [{"ts": ..., "t": 68.4}, ...].

    Pure function, so it's what the unit tests cover. It merges in the reading
    we just wrote (the Query is eventually consistent and may miss it), drops
    rows without a temperature, dedupes by ts (the newest value wins), sorts
    oldest first and rounds to one decimal.
    """
    by_ts = {}
    for item in items:
        ts, temp = item.get("ts"), item.get("temperature_2m")
        if ts and temp is not None:
            by_ts[ts] = temp
    if current_ts and current_temp is not None:
        by_ts[current_ts] = current_temp
    return [{"ts": ts, "t": round(float(by_ts[ts]), 1)} for ts in sorted(by_ts)]


def history_since(ts: str, hours: int = HISTORY_HOURS) -> str:
    """The ts string `hours` before ts, in the same "YYYY-MM-DDTHH:MMZ" format."""
    now = datetime.strptime(ts, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
    return (now - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%MZ")


def ping_heartbeat(suffix: str = "", body: dict | None = None) -> None:
    """Tell healthchecks.io how this run went. Never raises.

    A failed ping must not fail the run (or hide the real error), so every
    exception is logged and swallowed. The optional body shows up in the
    check's log on healthchecks.io.
    """
    if not HEARTBEAT_URL:
        return
    try:
        data = json.dumps(body or {}, default=to_json_safe).encode("utf-8")
        req = urllib.request.Request(HEARTBEAT_URL + suffix, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=5):
            pass
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"warning": "heartbeat_failed", "error": str(exc)}))


def handler(event, context):
    try:
        result = run()
    except Exception as exc:
        ping_heartbeat("/fail", {"error": f"{type(exc).__name__}: {exc}"})
        raise  # still fail the invocation, so the scheduler retries and CI sees it
    ping_heartbeat(body=result)
    return result


def run():
    data = fetch_current()
    current = data["current"]
    units = data.get("current_units", {})
    ts = current["time"] + "Z"  # e.g. 2026-12-12T00:15Z, sorts correctly as a string

    readings = {k: current[k] for k in FIELDS if current.get(k) is not None}

    # 1) History: one item per reading. Re-running in the same interval just
    #    overwrites the same item, so retries never create duplicates.
    table.put_item(Item={"location": LOCATION, "ts": ts, **readings})

    # 2) Last 24 hours for the chart. Optional: if the Query fails (missing
    #    permission, throttling), log it and still publish the live reading.
    history = None
    try:
        history = build_history(
            fetch_history(history_since(ts)), ts, readings.get("temperature_2m")
        )
    except Exception as exc:  # noqa: BLE001 - never let the chart break the card
        print(json.dumps({"warning": "history_unavailable", "error": str(exc)}))

    # 3) Latest snapshot for the website, served through CloudFront.
    latest = {
        "location": LOCATION,
        "updated_utc": ts,
        "current": readings,
        "units": {k: units.get(k) for k in readings},
        "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
    }
    if history is not None:
        latest["history"] = history
    s3.put_object(
        Bucket=SITE_BUCKET,
        Key=LATEST_KEY,
        Body=json.dumps(latest, default=to_json_safe).encode("utf-8"),
        ContentType="application/json",
        CacheControl="public, max-age=300",  # CloudFront/browsers refresh within 5 min
    )

    points = len(history) if history is not None else 0
    print(json.dumps({"stored": ts, "location": LOCATION, "history_points": points}))
    return {"stored": ts, "location": LOCATION, "history_points": points}
