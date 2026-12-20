"""Tests for scripts/data/export_weather.py. No AWS or network: moto fakes DynamoDB."""
import csv
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import export_weather as ex  # noqa: E402


def test_item_to_row_converts_decimals_and_adds_phoenix_time():
    row = ex.item_to_row({"location": "tucson", "ts": "2026-12-19T03:00Z",
                          "temperature_2m": Decimal("61.4"), "weather_code": Decimal("3")}, "dynamodb")
    assert row["ts_utc"] == "2026-12-19T03:00Z"
    assert row["ts_phoenix"] == "2026-12-18 20:00"   # UTC-7, previous calendar day
    assert row["temperature_2m"] == 61.4 and isinstance(row["temperature_2m"], float)
    assert row["weather_code"] == 3 and isinstance(row["weather_code"], int)
    assert row["wind_speed_10m"] is None and row["source"] == "dynamodb"


def test_item_without_timestamp_is_skipped():
    assert ex.item_to_row({"temperature_2m": 1}, "dynamodb") is None


def test_archive_columns_become_rows():
    payload = {"hourly": {"time": ["2021-01-01T00:00", "2021-01-01T01:00"],
                          "temperature_2m": [45.1, 44.0], "is_day": [0, 0]}}
    rows = ex.archive_to_rows(payload)
    assert [r["ts_utc"] for r in rows] == ["2021-01-01T00:00Z", "2021-01-01T01:00Z"]
    assert rows[1]["temperature_2m"] == 44.0 and rows[1]["precipitation"] is None
    assert rows[0]["source"] == "open-meteo-archive"


def test_year_ranges_split_by_calendar_year():
    assert list(ex.year_ranges(date(2021, 3, 1), date(2023, 2, 1))) == [
        (date(2021, 3, 1), date(2021, 12, 31)),
        (date(2022, 1, 1), date(2022, 12, 31)),
        (date(2023, 1, 1), date(2023, 2, 1)),
    ]


def test_write_outputs_sorted_csv_and_parquet(tmp_path):
    rows = [ex.item_to_row({"ts": t, "temperature_2m": 1}, "x") for t in ("2026-12-19T02:00Z", "2026-12-19T01:00Z")]
    paths = ex.write_outputs(rows, tmp_path, "t")
    with paths[0].open() as fh:
        got = list(csv.DictReader(fh))
    assert [r["ts_utc"] for r in got] == ["2026-12-19T01:00Z", "2026-12-19T02:00Z"]
    assert list(got[0].keys()) == ex.COLUMNS
    if len(paths) > 1:  # Parquet only when pandas + pyarrow are installed
        import pandas as pd
        assert len(pd.read_parquet(paths[1])) == 2


@pytest.fixture
def table(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                 "AWS_DEFAULT_REGION": "us-east-2"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(ex.time, "sleep", lambda s: None)
    with mock_aws():
        t = boto3.resource("dynamodb").create_table(
            TableName="weather-history",
            KeySchema=[{"AttributeName": "location", "KeyType": "HASH"},
                       {"AttributeName": "ts", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "location", "AttributeType": "S"},
                                  {"AttributeName": "ts", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST")
        for i in range(250):
            t.put_item(Item={"location": "tucson", "ts": f"2026-12-{10 + i // 24:02d}T{i % 24:02d}:00Z",
                             "temperature_2m": Decimal(50 + i % 20)})
        t.put_item(Item={"location": "phoenix", "ts": "2026-12-15T00:00Z", "temperature_2m": Decimal(99)})
        yield t


def test_query_all_follows_pagination_and_location(table):
    items = ex.query_all(table, "tucson")
    assert len(items) == 250  # 3 pages of up to 100
    assert all(i["location"] == "tucson" for i in items)


def test_query_all_since(table):
    items = ex.query_all(table, "tucson", since="2026-12-20T00:00Z")
    assert items and min(i["ts"] for i in items) >= "2026-12-20T00:00Z"


def test_dynamodb_command_writes_files(table, tmp_path, capsys):
    rc = ex.main(["--out-dir", str(tmp_path), "dynamodb"])
    assert rc == 0 and (tmp_path / "weather_hourly.csv").exists()
    assert "250 readings" in capsys.readouterr().out
