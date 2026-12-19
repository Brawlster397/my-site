"""Tests for the weather ingest Lambda.

build_history and history_since are pure and tested directly. The handler is
tested end to end against moto's fake DynamoDB and S3, with the Open-Meteo call
stubbed, so nothing here touches AWS or the internet.
"""
import importlib
import json
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TABLE, BUCKET = "weather-history-test", "site-test"


@pytest.fixture
def aws(monkeypatch):
    for k, v in {
        "TABLE_NAME": TABLE, "SITE_BUCKET": BUCKET, "AWS_DEFAULT_REGION": "us-east-2",
        "AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
    }.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        ddb = boto3.resource("dynamodb")
        ddb.create_table(
            TableName=TABLE,
            KeySchema=[{"AttributeName": "location", "KeyType": "HASH"},
                       {"AttributeName": "ts", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "location", "AttributeType": "S"},
                                  {"AttributeName": "ts", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        boto3.client("s3").create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "us-east-2"})
        sys.modules.pop("handler", None)  # import inside the mock so its clients are fake
        yield importlib.import_module("handler"), ddb.Table(TABLE)


def open_meteo(ts, temp):
    return {"current": {"time": ts, "temperature_2m": Decimal(str(temp)), "weather_code": 0,
                        "relative_humidity_2m": 14, "is_day": 1},
            "current_units": {"temperature_2m": "°F"}}


def latest_json():
    obj = boto3.client("s3").get_object(Bucket=BUCKET, Key="weather/latest.json")
    return json.loads(obj["Body"].read())


# ------------------------------------------------------------- pure helpers

@pytest.fixture
def h(aws):
    return aws[0]


def test_build_history_empty(h):
    assert h.build_history([]) == []


def test_build_history_sorts_dedupes_and_rounds(h):
    items = [
        {"ts": "2026-12-19T10:00Z", "temperature_2m": Decimal("60.04")},
        {"ts": "2026-12-19T08:00Z", "temperature_2m": Decimal("55.96")},
        {"ts": "2026-12-19T10:00Z", "temperature_2m": Decimal("61.0")},  # duplicate ts
        {"ts": "2026-12-19T09:00Z"},                                      # no temperature
    ]
    assert h.build_history(items) == [
        {"ts": "2026-12-19T08:00Z", "t": 56.0},
        {"ts": "2026-12-19T10:00Z", "t": 61.0},
    ]


def test_build_history_merges_current_reading(h):
    items = [{"ts": "2026-12-19T10:00Z", "temperature_2m": Decimal("60")}]
    out = h.build_history(items, "2026-12-19T11:00Z", Decimal("62.25"))
    assert out[-1] == {"ts": "2026-12-19T11:00Z", "t": 62.2}
    assert len(out) == 2


def test_build_history_current_wins_over_stale_copy(h):
    items = [{"ts": "2026-12-19T11:00Z", "temperature_2m": Decimal("50")}]
    assert h.build_history(items, "2026-12-19T11:00Z", Decimal("62")) == [
        {"ts": "2026-12-19T11:00Z", "t": 62.0}]


def test_build_history_ignores_missing_current(h):
    assert h.build_history([], "2026-12-19T11:00Z", None) == []


def test_history_since_crosses_midnight(h):
    assert h.history_since("2026-12-19T03:15Z") == "2026-12-18T03:15Z"
    assert h.history_since("2026-01-01T00:00Z", 1) == "2025-12-31T23:00Z"


# ---------------------------------------------------------- handler, mocked

def test_handler_writes_24h_history(aws, monkeypatch):
    h, table = aws
    start = datetime(2026, 12, 18, tzinfo=timezone.utc)
    for hour in range(30):  # 18T00:00 .. 19T05:00; only the last 24h should come back
        ts = (start + timedelta(hours=hour)).strftime("%Y-%m-%dT%H:%MZ")
        table.put_item(Item={"location": "tucson", "ts": ts, "temperature_2m": Decimal(50 + hour)})
    table.put_item(Item={"location": "phoenix", "ts": "2026-12-19T05:00Z",
                         "temperature_2m": Decimal(99)})  # other location must not leak in
    monkeypatch.setattr(h, "fetch_current", lambda: open_meteo("2026-12-19T06:00", 71.0))

    result = h.handler({}, None)
    doc = latest_json()

    ts = [p["ts"] for p in doc["history"]]
    assert ts[0] == "2026-12-18T06:00Z" and ts[-1] == "2026-12-19T06:00Z"
    assert ts == sorted(ts) and 99.0 not in [p["t"] for p in doc["history"]]
    assert doc["history"][-1]["t"] == 71.0
    assert result["history_points"] == len(doc["history"]) == 25
    assert doc["current"]["temperature_2m"] == 71


def test_handler_still_writes_latest_when_query_fails(aws, monkeypatch, capsys):
    h, _ = aws
    monkeypatch.setattr(h, "fetch_current", lambda: open_meteo("2026-12-19T06:00", 71.0))

    def denied(since):
        raise RuntimeError("AccessDeniedException: not authorized to perform dynamodb:Query")
    monkeypatch.setattr(h, "fetch_history", denied)

    result = h.handler({}, None)
    doc = latest_json()
    assert "history" not in doc and doc["current"]["temperature_2m"] == 71
    assert result["history_points"] == 0
    assert "history_unavailable" in capsys.readouterr().out


# ------------------------------------------------------------ heartbeat

class FakeUrlopen:
    """Records heartbeat requests instead of sending them."""
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, req, timeout=None):
        if self.fail:
            raise OSError("connection refused")
        self.calls.append({"url": req.full_url, "method": req.get_method(),
                           "body": json.loads(req.data), "timeout": timeout})
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_heartbeat_pinged_after_successful_run(aws, monkeypatch):
    h, _ = aws
    monkeypatch.setattr(h, "HEARTBEAT_URL", "https://hc-ping.com/test-uuid")
    monkeypatch.setattr(h, "fetch_current", lambda: open_meteo("2026-12-19T06:00", 71.0))
    fake = FakeUrlopen()
    monkeypatch.setattr(h.urllib.request, "urlopen", fake)

    result = h.handler({}, None)

    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["url"] == "https://hc-ping.com/test-uuid"
    assert call["method"] == "POST" and call["timeout"] == 5
    assert call["body"]["stored"] == result["stored"]


def test_heartbeat_fail_ping_and_error_still_raised(aws, monkeypatch):
    h, _ = aws
    monkeypatch.setattr(h, "HEARTBEAT_URL", "https://hc-ping.com/test-uuid")

    def broken():
        raise TimeoutError("Open-Meteo timed out")
    monkeypatch.setattr(h, "fetch_current", broken)
    fake = FakeUrlopen()
    monkeypatch.setattr(h.urllib.request, "urlopen", fake)

    with pytest.raises(TimeoutError):
        h.handler({}, None)
    assert [c["url"] for c in fake.calls] == ["https://hc-ping.com/test-uuid/fail"]
    assert "Open-Meteo timed out" in fake.calls[0]["body"]["error"]


def test_failed_heartbeat_does_not_fail_the_run(aws, monkeypatch, capsys):
    h, _ = aws
    monkeypatch.setattr(h, "HEARTBEAT_URL", "https://hc-ping.com/test-uuid")
    monkeypatch.setattr(h, "fetch_current", lambda: open_meteo("2026-12-19T06:00", 71.0))
    monkeypatch.setattr(h.urllib.request, "urlopen", FakeUrlopen(fail=True))

    result = h.handler({}, None)
    assert result["stored"] == "2026-12-19T06:00Z"
    assert latest_json()["current"]["temperature_2m"] == 71
    assert "heartbeat_failed" in capsys.readouterr().out


def test_no_heartbeat_when_url_unset(aws, monkeypatch):
    h, _ = aws
    monkeypatch.setattr(h, "HEARTBEAT_URL", "")
    monkeypatch.setattr(h, "fetch_current", lambda: open_meteo("2026-12-19T06:00", 71.0))
    fake = FakeUrlopen()
    monkeypatch.setattr(h.urllib.request, "urlopen", fake)

    h.handler({}, None)
    assert fake.calls == []
