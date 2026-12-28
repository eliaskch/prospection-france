"""Google Antigravity as the brain: sandboxed, signed in apart, never a fallback."""

import json
import sys

import pytest

from sellbird import antigravity as A
from sellbird.brain import Brain
from sellbird.codex import CodexError
from sellbird.config import BrainConfig
from sellbird.state import StateManager

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")

OK = {"conversation_id": "c1", "status": "SUCCESS", "response": '{"ok": true}',
      "usage": {"input_tokens": 100, "output_tokens": 5, "thinking_tokens": 2,
                "cache_read_tokens": 60}}


@pytest.fixture
def home(tmp_path, monkeypatch):
    cli = tmp_path / "agy" / A._CLI_DIR
    cli.mkdir(parents=True)
    (cli / A._TOKEN).write_text("fake-token")
    (cli / "conversations").mkdir()
    (cli / "conversations" / "old.db").write_text("private")
    monkeypatch.setenv("SELLBIRD_AGY_HOME", str(tmp_path / "agy"))
    return tmp_path / "agy"


@pytest.fixture
def fake(home, tmp_path, monkeypatch):
    """A stand-in for bwrap that records how it was started and prints ``reply``."""
    script = tmp_path / "bwrap"
    log = tmp_path / "log.json"

    def install(reply="", code=0, err="", sleep=0):
        script.write_text(
            f"#!{sys.executable}\nimport json,os,sys,time\n"
            "box=sys.argv[sys.argv.index('/h')-1]\n"
            "files=sorted(os.path.relpath(os.path.join(d,f),box) for d,_,fs in os.walk(box) for f in fs)\n"
            f"json.dump({{'argv':sys.argv,'stdin':sys.stdin.read(),'files':files,'box':box}},open({str(log)!r},'w'))\n"
            f"time.sleep({sleep})\nsys.stdout.write({reply!r})\nsys.stderr.write({err!r})\nsys.exit({code})\n")
        script.chmod(0o755)
        monkeypatch.setattr(A, "find_agy", lambda: "/usr/bin/true")
        monkeypatch.setattr(A.shutil, "which", lambda name: str(script) if name == "bwrap" else None)
        return lambda: json.loads(log.read_text())
    return install


@pytest.mark.asyncio
async def test_a_call_is_boxed_in_and_leaves_nothing(fake):
    seen = fake(json.dumps(OK))
    result = await A.AntigravityClient().run("secret prompt", timeout=20)
    call = seen()
    assert result.text == '{"ok": true}' and result.model == A.DEFAULT_MODEL
    assert result.usage == {"input_tokens": 40, "output_tokens": 7, "cache_read_tokens": 60}
    # On stdin, never in argv where other local users could read it.
    assert "secret prompt" in call["stdin"] and "secret prompt" not in " ".join(call["argv"])
    rules = json.loads(call["argv"][call["argv"].index("--settings") + 1])
    assert set(rules["permissions"]["deny"]) >= {"command(*)", "read_file(*)", "write_file(*)",
                                                 "read_url(*)", "mcp(*)"}
    assert "--clearenv" in call["argv"] and "--unshare-pid" in call["argv"]
    # Only the sign-in goes in, and the throwaway home is gone afterwards.
    assert call["files"] == [str(A._CLI_DIR / A._TOKEN)]
    assert not A.Path(call["box"]).exists()


@pytest.mark.parametrize("error,kind,retry", [
    ("RESOURCE_EXHAUSTED: weekly quota", "usage_limit", False),
    ("Please sign in to continue", "auth", False),
    ("model foo is not available for your account", "setup", False),
    ('--settings: unknown setting "permissions"', "isolation", False),
    ("backend overloaded", "protocol", True)])
@pytest.mark.asyncio
async def test_failures_have_a_kind_and_never_repeat_the_cli(fake, error, kind, retry):
    for reply, code, err in ((json.dumps({"status": "ERROR", "error": error}), 1, ""), ("", 1, error)):
        fake(reply, code, err)
        with pytest.raises(CodexError) as exc:
            await A.AntigravityClient().run("p", timeout=20)
        assert exc.value.kind == kind and exc.value.retryable is retry
        assert error not in str(exc.value)


@pytest.mark.asyncio
async def test_nothing_runs_without_the_sandbox_or_a_sign_in(home, monkeypatch):
    monkeypatch.setattr(A, "find_agy", lambda: "/usr/bin/true")
    monkeypatch.setattr(A.shutil, "which", lambda name: None)
    with pytest.raises(CodexError) as exc:
        await A.AntigravityClient().run("p", timeout=5)
    assert exc.value.kind == "isolation"
    monkeypatch.setattr(A.shutil, "which", lambda name: "/usr/bin/true")
    (home / A._CLI_DIR / A._TOKEN).unlink()
    with pytest.raises(CodexError) as exc:
        await A.AntigravityClient().run("p", timeout=5)
    assert exc.value.kind == "auth"


@pytest.mark.asyncio
async def test_a_hung_call_is_killed_and_cleaned_up(fake):
    seen = fake(json.dumps(OK), sleep=30)
    with pytest.raises(CodexError) as exc:
        await A.AntigravityClient().run("p", timeout=1.5)
    assert exc.value.kind == "timeout" and exc.value.retryable
    assert not A.Path(seen()["box"]).exists()


@pytest.mark.asyncio
async def test_preflight_wants_a_model_this_account_has(fake):
    fake(f"Fetching available models...\n{A.DEFAULT_MODEL}\tGemini\n")
    await A.AntigravityClient().preflight()
    with pytest.raises(CodexError) as exc:
        await A.AntigravityClient("gemini-nope").preflight()
    assert exc.value.kind == "setup"


def test_quota_reads_the_group_that_meters_the_model():
    def bucket(i, w, left):
        return {"id": i, "window": w, "remaining_fraction": left, "reset_time": "2027-01-01T00:00:00Z"}
    payload = {"command": {"data": {"groups": [
        {"buckets": [bucket("gemini-weekly", "weekly", 0.75), bucket("gemini-5h", "5h", 1)]},
        {"buckets": [bucket("3p-weekly", "weekly", 0.1)]}]}}}
    assert A.parse_quota(payload, "")["seven_day"]["utilization"] == 25
    assert A.parse_quota(payload, "")["five_hour"]["utilization"] == 0
    assert A.parse_quota(payload, "claude-opus-5-5-low")["seven_day"]["utilization"] == 90
    assert A.parse_quota({}, "") is None


@pytest.mark.asyncio
async def test_the_brain_counts_it_apart_and_never_falls_back(fake, tmp_path):
    state = StateManager(str(tmp_path / "s.db"))
    await state.init_db()
    brain = Brain(state, BrainConfig(provider="antigravity"))
    fake(json.dumps(OK))
    assert await brain.think_json("p", agent="writer", task="t") == {"ok": True}
    assert await state.get_usage_today("antigravity") == 1
    assert await state.get_usage_today("claude") == 0
    assert (await state.usage_by_provider())[0]["provider"] == "antigravity"
    fake("", 1, "Please sign in")
    assert await brain.think("p") == ""
    assert "signed out" in brain.paused_reason and brain.provider_label == "Antigravity"
    assert await state.get_usage_today("claude") == 0
