"""The plugin states and enforces no rule of rdy's."""

import pytest

from test_register import ROOT, FakeContext, _load_plugin

ACTS = [
    ("mcp__rdy__rdy_answer", {"ref": "Q-water@1", "card_hash": "abc", "choice": "yes"}),
    ("terminal", {"command": "rdy approve P-abc123@1"}),
    ("terminal", {"command": "rdy approve P-abc123@1 --relayed-by agent:hermes --evidence yes"}),
    ("terminal", {"command": "RDY_ACTOR=agent:other rdy status"}),
    ("terminal", {"command": "hermes rdy setup --apply"}),
]


def hook():
    ctx = FakeContext()
    _load_plugin().register(ctx)
    return ctx.hooks[0][1]


@pytest.mark.parametrize("tool,args", ACTS)
def test_the_hook_blocks_nothing(tool, args):
    assert hook()(tool_name=tool, args=args, session_id="s1", task_id="t") is None


@pytest.mark.parametrize("tool,args", ACTS)
def test_the_hook_blocks_nothing_through_the_wrapper(tool, args):
    wrapped = {"calls": [{"name": tool, "arguments": args}]}
    assert hook()(tool_name="tool_call", args=wrapped, session_id="s1", task_id="t") is None


def shipped_text_files():
    skipped = {"tests", ".git", "__pycache__", ".pytest_cache"}
    return sorted(p for p in ROOT.rglob("*")
                  if p.is_file() and not skipped & set(p.relative_to(ROOT).parts))


@pytest.mark.parametrize("words", ["only a person", "relays are off", "approve_in_hermes",
                                   "do not call rdy_session"])
def test_no_shipped_text_states_the_old_rules(words):
    found = [str(p.relative_to(ROOT)) for p in shipped_text_files()
             if words in " ".join(p.read_text(encoding="utf-8").split()).lower()]
    assert {"README.md", "plugin.yaml"} <= {p.name for p in shipped_text_files()}
    assert found == []
