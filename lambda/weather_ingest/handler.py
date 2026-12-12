"""Hourly weather ingest: Open-Meteo -> DynamoDB (history) + S3 (latest.json).

Triggered by EventBridge Scheduler. Uses only the Python standard library plus
boto3, which is already included in the Lambda Python runtime, so the deploy
zip is just this one file.
"""
import json
import os
import urllib.parse
import urllib.request
from decimal import Decimal

import boto3

TABLE_NAME = os.environ["TABLE_NAME"]
SITE_BUCKET = os.environ["SITE_BUCKET"]
LATEST_KEY = os.environ.get("LATEST_KEY", "weather/latest.json")
LOCATION = os.environ.get("LOCATION_NAME", "tucson")
LATITUDE = os.environ.get("LATITUDE", "32.2226")
LONGITUDE = os.environ.get("LONGITUDE", "-110.9747")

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


def handler(event, context):
    data = fetch_current()
    current = data["current"]
    units = data.get("current_units", {})
    ts = current["time"] + "Z"  # e.g. 2026-12-12T00:15Z, sorts correctly as a string

    readings = {k: current[k] for k in FIELDS if current.get(k) is not None}

    # 1) History: one item per reading. Re-running in the same interval just
    #    overwrites the same item, so retries never create duplicates.
    table.put_item(Item={"location": LOCATION, "ts": ts, **readings})

    # 2) Latest snapshot for the website, served through CloudFront.
    latest = {
        "location": LOCATION,
        "updated_utc": ts,
        "current": readings,
        "units": {k: units.get(k) for k in readings},
        "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
    }
    s3.put_object(
        Bucket=SITE_BUCKET,
        Key=LATEST_KEY,
        Body=json.dumps(latest, default=to_json_safe).encode("utf-8"),
        ContentType="application/json",
        CacheControl="public, max-age=300",  # CloudFront/browsers refresh within 5 min
    )

    print(json.dumps({"stored": ts, "location": LOCATION}))
    return {"stored": ts, "location": LOCATION}
