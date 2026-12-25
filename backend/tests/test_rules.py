import pytest

from omnihub.core import check_settings
from omnihub.defaults import SETTINGS
from omnihub.rules import RuleSet, merge


def test_layers_merge_in_order():
    r = merge(RuleSet(prompt="G", temperature=0.1, effort="low", blocked_tools=["run_command"]),
              RuleSet(prompt="R", effort="high", max_tokens=50), RuleSet(prompt="M", temperature=0.9, blocked_tools=["computer"]), role_prompt="JOB")
    assert r.system == "G\n\nJOB\n\nR\n\nM"
    assert (r.temperature, r.effort, r.max_tokens) == (0.9, "high", 50)
    assert r.sources == {"temperature": "model", "effort": "role", "max_tokens": "role"}
    assert r.blocked_tools == ["run_command", "computer"]


def test_replace_drops_earlier_text_only():
    r = merge(RuleSet(prompt="G", effort="low"), RuleSet(prompt="only this", prompt_mode="replace"), RuleSet(), role_prompt="JOB")
    assert r.system == "JOB\n\nonly this" and r.effort == "low"


def test_a_global_block_cannot_be_undone():
    r = merge(RuleSet(blocked_tools=["mcp__*"]), RuleSet(allowed_tools=["mcp__x__y", "read_file"]), RuleSet())
    assert not r.permits("mcp__x__y") and r.permits("read_file") and not r.permits("write_file")


async def test_rules_reach_the_model(kit):
    app = await kit.boot(lambda req: "ok")
    roles = [{**r, "rules": {"prompt": "ROLE RULE", "max_tokens": 77}} if r["id"] == "architect" else r for r in app.settings["roles"]]
    await app.save_settings({"global_rules": {"prompt": "GLOBAL RULE", "effort": "low", "blocked_tools": ["run_command"]}, "roles": roles,
                             "model_rules": {"demo/scripted": {"prompt": "MODEL RULE", "effort": "max"}}})
    await kit.settle(await kit.chat())
    [req] = kit.mock.requests
    at = [req.system.index(x) for x in ("GLOBAL RULE", "ROLE RULE", "MODEL RULE")]
    assert at == sorted(at) and req.effort == "max" and req.max_tokens == 77
    assert "run_command" not in [t.name for t in req.tools] and "write_file" in [t.name for t in req.tools]
    await kit.settle(await kit.chat(id="t2", effort="medium"))
    assert kit.mock.requests[-1].effort == "medium"  # the quick bar wins for one chat


@pytest.mark.parametrize("bad", [{"roles": []}, {"limits": {**SETTINGS["limits"], "retries": -1}}, {"global_rules": {"effort": "huge"}},
                                 {"computer": {**SETTINGS["computer"], "kill_hotkeys": []}}, {"roles": SETTINGS["roles"][1:]}])
def test_broken_settings_are_refused(bad):
    with pytest.raises(ValueError):
        check_settings({**SETTINGS, **bad})
