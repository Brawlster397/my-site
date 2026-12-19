"""Tests for scripts/pr_review/review.py. No network: the API call is stubbed."""
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import review  # noqa: E402

GITLEAKS = [{
    "RuleID": "aws-access-token", "Description": "AWS", "File": "site/config.js",
    "StartLine": 3, "Commit": "abcdef1234567890", "Secret": "AKIAEXAMPLEEXAMPLE12",
    "Match": "key = AKIAEXAMPLEEXAMPLE12",
}]

CHECKOV_ONE = {"check_type": "terraform", "results": {"failed_checks": [
    {"check_id": "CKV_AWS_117", "check_name": "Lambda in a VPC", "resource": "aws_lambda_function.weather_ingest",
     "file_path": "/weather/main.tf", "file_line_range": [97, 132], "guideline": "https://example.com/117"},
    {"check_id": "CKV_AWS_68", "check_name": "CloudFront WAF", "resource": "aws_cloudfront_distribution.site",
     "file_path": "/generated.tf", "file_line_range": [5, 80]},
]}}


def write(tmp_path, name, content):
    p = tmp_path / name
    p.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return p


# ----------------------------------------------------------------- loading

def test_gitleaks_drops_secret_values(tmp_path):
    out = review.load_gitleaks(write(tmp_path, "g.json", GITLEAKS))
    assert out == [{"rule": "aws-access-token", "file": "site/config.js", "line": 3, "commit": "abcdef1"}]
    assert "AKIA" not in json.dumps(out)


def test_missing_or_empty_reports_are_empty(tmp_path):
    assert review.load_gitleaks(tmp_path / "nope.json") == []
    assert review.load_checkov(write(tmp_path, "c.json", "")) == []


def test_checkov_paths_normalised_and_both_shapes(tmp_path):
    one = review.load_checkov(write(tmp_path, "one.json", CHECKOV_ONE))
    many = review.load_checkov(write(tmp_path, "many.json", [CHECKOV_ONE, {"results": {}}]))
    assert one == many
    assert [c["file"] for c in one] == ["tf/weather/main.tf", "tf/generated.tf"]
    assert one[0]["line"] == 97


def test_checkov_summary_only_report(tmp_path):
    # With no resources Checkov can print just a summary object.
    assert review.load_checkov(write(tmp_path, "s.json", {"passed": 0, "failed": 0})) == []


# --------------------------------------------------------------- summarize

def test_summarize_keeps_only_changed_files():
    findings = review.summarize([], [
        {"id": "A", "name": "", "resource": "", "file": "tf/weather/main.tf", "line": 1, "guideline": ""},
        {"id": "B", "name": "", "resource": "", "file": "tf/generated.tf", "line": 1, "guideline": ""},
    ], ["tf/weather/main.tf", "README.md"])
    assert [c["id"] for c in findings["checkov_in_pr"]] == ["A"]
    assert findings["checkov_elsewhere"] == 1


DIFF = """diff --git a/tf/weather/main.tf b/tf/weather/main.tf
--- a/tf/weather/main.tf
+++ b/tf/weather/main.tf
@@ -100,3 +100,4 @@ resource "aws_lambda_function" "weather_ingest" {
   memory_size = 128
-  timeout     = 15
+  timeout     = 30
+  publish     = true
   handler     = "handler.handler"
diff --git a/site/new.html b/site/new.html
new file mode 100644
--- /dev/null
+++ b/site/new.html
@@ -0,0 +1,2 @@
+<p>hi</p>
+<p>there</p>
diff --git a/old.txt b/old.txt
deleted file mode 100644
--- a/old.txt
+++ /dev/null
@@ -1 +0,0 @@
-bye
"""


def test_changed_lines_tracks_new_line_numbers():
    lines = review.changed_lines(DIFF)
    assert lines["tf/weather/main.tf"] == {101, 102}
    assert lines["site/new.html"] == {1, 2}
    assert "old.txt" not in lines


def test_summarize_with_diff_keeps_only_touched_resources():
    lam = {"id": "L", "name": "", "resource": "", "file": "tf/weather/main.tf", "line": 97, "end_line": 132, "guideline": ""}
    table = {"id": "T", "name": "", "resource": "", "file": "tf/weather/main.tf", "line": 38, "end_line": 60, "guideline": ""}
    f = review.summarize([], [lam, table], ["tf/weather/main.tf"], DIFF)
    assert [c["id"] for c in f["checkov_in_pr"]] == ["L"]
    assert f["checkov_elsewhere"] == 1


def test_gate_fails_only_on_secrets(tmp_path):
    clean = write(tmp_path, "clean.json", review.summarize([], [], []))
    dirty = write(tmp_path, "dirty.json", review.summarize([{"rule": "x", "file": "f", "line": 1, "commit": "c"}], [], []))
    assert review.main(["gate", "--findings", str(clean)]) == 0
    assert review.main(["gate", "--findings", str(dirty)]) == 1


def test_summarize_cli_writes_findings_and_job_summary(tmp_path):
    out, summary = tmp_path / "f.json", tmp_path / "summary.md"
    rc = review.main(["summarize", "--gitleaks", str(write(tmp_path, "g.json", GITLEAKS)),
                      "--checkov", str(write(tmp_path, "c.json", CHECKOV_ONE)),
                      "--changed", str(write(tmp_path, "ch.txt", "tf/weather/main.tf\n")),
                      "--out", str(out), "--summary", str(summary)])
    assert rc == 0
    f = json.loads(out.read_text())
    assert len(f["secrets"]) == 1 and len(f["checkov_in_pr"]) == 1
    text = summary.read_text()
    assert "CKV_AWS_117" in text and "AKIA" not in text


# ------------------------------------------------------------------- AI

def test_prompt_truncates_long_diffs():
    p = review.build_prompt(review.summarize([], [], []), "x" * 100, max_chars=10)
    assert "x" * 10 in p and "x" * 11 not in p and "truncated" in p


def test_sanitize_neutralises_mentions_and_markers():
    out = review.sanitize(f"Ping @octocat {review.MARKER} <!-- hidden --> email a@b.com")
    assert "@octocat" not in out and "@\u200boctocat" in out
    assert review.MARKER not in out and "hidden" not in out


def test_comment_has_marker_and_scanner_section():
    c = review.render_comment(review.summarize([], [], []), None, note="skipped")
    assert c.startswith(review.MARKER) and "#### Scanners" in c and "_skipped_" in c


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_call_claude_sends_key_and_parses_text(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["headers"] = {k.lower(): v for k, v in req.header_items()}
        seen["body"] = json.loads(req.data)
        return FakeResp(json.dumps({"content": [{"type": "text", "text": "### Summary\nfine"}]}).encode())
    monkeypatch.setattr(review.urllib.request, "urlopen", fake)
    assert review.call_claude("hi", "sk-test", "some-model") == "### Summary\nfine"
    assert seen["headers"]["x-api-key"] == "sk-test"
    assert seen["body"]["model"] == "some-model" and seen["body"]["system"] == review.SYSTEM_PROMPT


def run_ai(tmp_path, monkeypatch, key, urlopen=None, diff="+ change\n"):
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    if urlopen:
        monkeypatch.setattr(review.urllib.request, "urlopen", urlopen)
    out = tmp_path / "review.md"
    rc = review.main(["ai", "--findings", str(write(tmp_path, "f.json", review.summarize([], [], []))),
                      "--diff", str(write(tmp_path, "pr.diff", diff)), "--out", str(out)])
    return rc, out.read_text()


def test_ai_without_key_still_writes_comment(tmp_path, monkeypatch):
    rc, text = run_ai(tmp_path, monkeypatch, "")
    assert rc == 0 and "no ANTHROPIC_API_KEY" in text and "#### Scanners" in text


def test_ai_http_error_is_a_note_not_a_failure(tmp_path, monkeypatch, capsys):
    def boom(req, timeout=None):
        raise urllib.error.HTTPError(review.API_URL, 529, "Overloaded", {}, None)
    rc, text = run_ai(tmp_path, monkeypatch, "sk-test", boom)
    assert rc == 0 and "unavailable this run (529)" in text
    assert "sk-test" not in text and "sk-test" not in capsys.readouterr().out


def test_ai_success_includes_review(tmp_path, monkeypatch):
    def ok(req, timeout=None):
        return FakeResp(json.dumps({"content": [{"type": "text", "text": "### Summary\nLGTM @someone"}]}).encode())
    rc, text = run_ai(tmp_path, monkeypatch, "sk-test", ok)
    assert rc == 0 and "#### Claude's review" in text and "@\u200bsomeone" in text


def test_thinking_only_reply_explains_itself(tmp_path, monkeypatch):
    # What happened on PR #7: max_tokens ran out during thinking.
    def thinking_only(req, timeout=None):
        assert json.loads(req.data)["max_tokens"] == review.MAX_OUTPUT_TOKENS
        return FakeResp(json.dumps({"stop_reason": "max_tokens",
                                    "content": [{"type": "thinking", "thinking": ""}]}).encode())
    rc, text = run_ai(tmp_path, monkeypatch, "sk-test", thinking_only)
    assert rc == 0
    assert "stop_reason=max_tokens" in text and "blocks=thinking" in text


def test_text_after_thinking_block_is_used(monkeypatch):
    def ok(req, timeout=None):
        return FakeResp(json.dumps({"stop_reason": "end_turn", "content": [
            {"type": "thinking", "thinking": ""}, {"type": "text", "text": "### Summary\nok"}]}).encode())
    monkeypatch.setattr(review.urllib.request, "urlopen", ok)
    assert review.call_claude("hi", "sk-test") == "### Summary\nok"


def test_null_block_type_does_not_crash(tmp_path, monkeypatch):
    def odd(req, timeout=None):
        return FakeResp(json.dumps({"stop_reason": None,
                                    "content": [{"type": None}, "junk", {"type": "thinking"}]}).encode())
    rc, text = run_ai(tmp_path, monkeypatch, "sk-test", odd)
    assert rc == 0 and "no review text" in text and "blocks=none,thinking" in text


def test_api_values_are_reduced_to_safe_labels(tmp_path, monkeypatch):
    def nasty(req, timeout=None):
        return FakeResp(json.dumps({"stop_reason": "<img src=x> @admin ![](http://evil)",
                                    "content": []}).encode())
    rc, text = run_ai(tmp_path, monkeypatch, "sk-test", nasty)
    assert rc == 0 and "stop_reason=imgsrcxadminhttpevil" in text
    assert "<img" not in text and "@admin" not in text and "](http" not in text


def test_unexpected_runtime_error_text_is_not_posted(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "call_claude", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("secret detail sk-test")))
    rc, text = run_ai(tmp_path, monkeypatch, "sk-test")
    assert rc == 0 and "(RuntimeError)" in text and "secret detail" not in text


def test_truncated_review_is_marked(monkeypatch):
    def cut(req, timeout=None):
        return FakeResp(json.dumps({"stop_reason": "max_tokens",
                                    "content": [{"type": "text", "text": "### Summary\npartial"}]}).encode())
    monkeypatch.setattr(review.urllib.request, "urlopen", cut)
    out = review.call_claude("hi", "sk-test")
    assert out.startswith("### Summary\npartial") and "cut off at the output limit" in out
