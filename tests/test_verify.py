"""Determinism and safety tests for the repo-root verify tool.

The module fixture replays every command twice against one seeded directory.
That is slow on purpose: it is the proof that a second run matches the first
byte for byte, and that ``check`` accepts that result.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERIFY = ROOT / "verify.py"
BASELINES = ROOT / "verify_baselines"

sys.path.insert(0, str(ROOT))
import verify  # noqa: E402


def invoke(*args: str, root: Path, baselines: Path = BASELINES, env=None) -> subprocess.CompletedProcess:
    command = [sys.executable, str(VERIFY), *args, "--root", str(root), "--baselines", str(baselines)]
    return subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _must(result: subprocess.CompletedProcess, *args: str) -> subprocess.CompletedProcess:
    if result.returncode != 0:
        raise AssertionError(
            f"{args} exited {result.returncode}\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return result


@pytest.fixture(scope="module")
def proof(tmp_path_factory):
    """Run seed, every flow, and every page twice, then check once."""
    root = tmp_path_factory.mktemp("verify-state")
    captured = {"root": root}

    first = _must(invoke("seed", root=root), "seed")
    manifest = (root / "manifest.json").read_bytes()
    candles = (root / "candles" / "BTC-USD_FIVE_MINUTE.json").read_bytes()
    second = _must(invoke("seed", root=root), "seed")
    captured["seed"] = (first.stdout, second.stdout, manifest, candles)

    captured["flows"] = {}
    for flow in ("paper", "backtest", "regime"):
        first = _must(invoke("run", flow, root=root), "run", flow)
        blob = (root / "runs" / f"{flow}.json").read_bytes()
        second = _must(invoke("run", flow, root=root), "run", flow)
        captured["flows"][flow] = (first.stdout, second.stdout, blob)

    captured["pages"] = {}
    for page in ("portfolio", "orders", "config", "report"):
        first = _must(invoke("screenshot", page, root=root), "screenshot", page)
        blob = (root / "snapshots" / f"{page}.json").read_bytes()
        second = _must(invoke("screenshot", page, root=root), "screenshot", page)
        captured["pages"][page] = (first.stdout, second.stdout, blob)

    captured["check"] = _must(invoke("check", root=root), "check")
    return captured


def test_seed_is_deterministic(proof):
    first, second, manifest, candles = proof["seed"]
    root = proof["root"]
    assert first == second
    assert "live_trading: false" in first
    assert "network: false" in first
    assert (root / "manifest.json").read_bytes() == manifest
    assert (root / "candles" / "BTC-USD_FIVE_MINUTE.json").read_bytes() == candles


def test_flows_are_deterministic(proof):
    root = proof["root"]
    for flow, (first, second, blob) in proof["flows"].items():
        assert first == second, flow
        assert "live_orders: 0" in first
        assert "network_calls: 0" in first
        assert (root / "runs" / f"{flow}.json").read_bytes() == blob
        document = json.loads(blob)
        assert document["live_orders"] == 0
        assert document["network_calls"] == 0
        assert document["credentials_used"] is False
        assert document["dry_run"] is True
        assert document["broker"] in ("paper", "backtest", "none")


def test_screenshots_are_deterministic(proof):
    root = proof["root"]
    for page, (first, second, blob) in proof["pages"].items():
        assert first == second, page
        assert "format: json" in first
        assert (root / "snapshots" / f"{page}.json").read_bytes() == blob


def test_check_passes(proof):
    result = proof["check"]
    assert result.returncode == 0
    assert "17 passed, 0 failed" in result.stdout
    assert "FAIL " not in result.stdout


def test_check_fails_when_paper_output_changes(proof, tmp_path):
    dest = tmp_path / "drift"
    shutil.copytree(proof["root"], dest)
    path = dest / "runs" / "paper.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["ending_equity"] = "0"
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    result = invoke("check", root=dest)
    assert result.returncode == 1
    assert "FAIL run_paper_matches_baseline:" in result.stdout
    assert "1 failed" in result.stdout


def test_check_fails_when_dry_run_disabled(proof, tmp_path):
    dest = tmp_path / "live"
    shutil.copytree(proof["root"], dest)
    config = dest / "config.yaml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("dry_run: true", "dry_run: false", 1),
        encoding="utf-8",
    )

    result = invoke("check", root=dest)
    assert result.returncode == 1
    assert "FAIL verify_offline:" in result.stdout
    assert "dry_run must be true" in result.stdout
    assert "FAIL seed_integrity:" in result.stdout

    refused = invoke("run", "paper", root=dest)
    assert refused.returncode == 1
    assert "refusing to run" in refused.stderr
    assert "dry_run is false" in refused.stderr


def test_check_fails_when_a_trade_is_marked_crash(proof, tmp_path):
    dest = tmp_path / "crash"
    shutil.copytree(proof["root"], dest)
    path = dest / "runs" / "backtest.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["trades"], "backtest produced no trades to mutate"
    document["trades"][0]["regime"] = "CRASH"
    path.write_text(json.dumps(document), encoding="utf-8")

    result = invoke("check", root=dest)
    assert result.returncode == 1
    assert "FAIL no_crash_entries:" in result.stdout
    assert "CRASH" in result.stdout


def test_unknown_flow_lists_flows(tmp_path):
    result = invoke("run", "live", root=tmp_path)
    assert result.returncode == 2
    assert "unknown flow 'live'" in result.stderr
    for name in ("paper", "backtest", "regime"):
        assert name in result.stderr


def test_unknown_page_lists_pages(tmp_path):
    result = invoke("screenshot", "dashboard", root=tmp_path)
    assert result.returncode == 2
    assert "unknown page 'dashboard'" in result.stderr
    for name in ("portfolio", "orders", "config", "report"):
        assert name in result.stderr


def test_screenshot_portfolio_requires_paper_run(tmp_path):
    seeded = invoke("seed", root=tmp_path)
    assert seeded.returncode == 0
    result = invoke("screenshot", "portfolio", root=tmp_path)
    assert result.returncode == 1
    assert "run paper" in result.stderr


def test_check_fails_without_a_seed(tmp_path):
    result = invoke("check", root=tmp_path)
    assert result.returncode == 1
    assert "FAIL seed_present:" in result.stdout


def test_ambient_credentials_do_not_change_the_paper_run(proof):
    env = os.environ.copy()
    env["COINBOT_API_KEY"] = "organizations/example-org/apiKeys/example-key"
    env["COINBOT_API_SECRET"] = "not-a-real-secret"
    env["COINBOT_KEY_FILE"] = "/tmp/verify-does-not-exist.json"
    env["COINBOT_DRY_RUN"] = "false"
    before = (proof["root"] / "runs" / "paper.json").read_bytes()
    result = invoke("run", "paper", root=proof["root"], env=env)
    assert result.returncode == 0, result.stderr
    assert (proof["root"] / "runs" / "paper.json").read_bytes() == before
    assert "live_orders: 0" in result.stdout


def test_network_guard_blocks_live_client_and_broker():
    import requests

    import coinbot.exchange.rest as rest
    import coinbot.execution.live as live

    originals = (
        rest.CoinbaseClient.__init__,
        live.LiveBroker.__init__,
        requests.sessions.Session.send,
    )
    try:
        verify.install_network_guard()
        with pytest.raises(RuntimeError, match="verify mode"):
            rest.CoinbaseClient()
        with pytest.raises(RuntimeError, match="verify mode"):
            live.LiveBroker()
        with pytest.raises(RuntimeError, match="verify mode"):
            requests.sessions.Session().send(requests.Request("GET", "https://api.coinbase.com").prepare())
    finally:
        rest.CoinbaseClient.__init__ = originals[0]
        live.LiveBroker.__init__ = originals[1]
        requests.sessions.Session.send = originals[2]
