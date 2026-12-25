"""/rdy and hermes rdy status, with a fake store command."""

import json
import sys

import pytest

from test_register import FakeContext, _load_plugin

SID = "20260101_090000_abc123"

FAKE_STORE = """\
import json, os, sys, time
mode, log = sys.argv[1], sys.argv[2]
with open(log, "a") as out:
    out.write(json.dumps([sys.argv[3:], os.environ.get("RDY_ACTOR")]) + "\\n")
if mode == "fail":
    sys.exit(3)
if mode == "hang":
    time.sleep(30)
if mode == "garbage":
    print("not rdy")
    sys.exit(0)
items = []
if mode == "cards":
    items = [{"ref": "P-abc123@1", "kind": "approve"}, {"ref": "Q-water@1", "kind": "answer"}]
if mode == "many":
    items = [{"ref": "Q-%02d@1" % i, "kind": "answer"} for i in range(14)]
print(json.dumps({"items": items, "not_ready": [], "omitted": 3 if mode == "many" else 0,
                  "snoozed": 0}))
"""


@pytest.fixture
def store(tmp_path):
    script = tmp_path / "fake_store.py"
    script.write_text(FAKE_STORE)

    def make(mode="cards", name="beds", **more):
        command = [sys.executable, str(script), mode, str(tmp_path / "calls.log")]
        return {"name": name, "server": "rdy", "command": command, **more}

    make.log = tmp_path / "calls.log"
    return make


class Plugin:
    def __init__(self, settings):
        module = _load_plugin()
        self.ctx = FakeContext(settings)
        module.register(self.ctx)
        self.hooks = dict(self.ctx.hooks)

    def rdy(self, args="", sid=SID):
        return self.ctx.slash["rdy"](args, session_id=sid)

    def after(self, tool, args, result="{}", sid=SID, status="ok"):
        self.hooks["post_tool_call"](
            tool_name=tool, args=args, session_id=sid, status=status, result=result)

    def status(self, capsys):
        handler = self.ctx.commands[0][2]
        handler(type("Args", (), {"rdy_command": "status"})())
        return capsys.readouterr().out


def warned(*ids):
    """A tool result as Hermes hands it over: rdy's JSON inside a string."""
    rows = [{"code": "W_KUNGFU", "message": "A ruleset covers this action and has not been loaded.",
             "fix": f'Call rdy_instructions {{load: ["{i}"]}} and read it.', "ruleset": i}
            for i in ids]
    return json.dumps({"result": json.dumps({"warnings": rows})})


def test_status_of_a_session(store):
    plugin = Plugin({"stores": [store()]})
    plugin.after("mcp__rdy__rdy_write", {}, warned("project:d-SEED1", "project:d-WATR1"))
    plugin.after("mcp__rdy__rdy_instructions", {"load": ["project:d-SEED1"]})
    assert plugin.rdy().split("\n") == [
        "rdy status for this session.",
        f"Session id: {SID}.",
        "Store beds: rulesets loaded in this session, as seen by the plugin: project:d-SEED1.",
        "Store beds: rdy said these rulesets apply and are not loaded: project:d-WATR1.",
        "Store beds: 2 cards are pending: P-abc123@1 (approve), Q-water@1 (answer).",
    ]
    assert json.loads(store.log.read_text().splitlines()[-1]) == [
        ["--json", "pending"], "agent:hermes"]


def test_status_of_another_session_has_none_of_it(store):
    plugin = Plugin({"stores": [store("empty")]})
    plugin.after("mcp__rdy__rdy_instructions", {"load": ["project:d-SEED1"]})
    plugin.after("mcp__rdy__rdy_read", {}, warned("project:d-WATR1"))
    text = plugin.rdy(sid="other")
    assert "as seen by the plugin: none yet." in text
    assert "are not loaded: none seen." in text
    assert "Store beds: no cards are pending." in text


def test_warnings_from_other_tools_are_not_counted(store):
    plugin = Plugin({"stores": [store("empty")]})
    plugin.after("read_file", {}, warned("project:d-WATR1"))
    plugin.after("mcp__rdy__rdy_read", {}, "A file that says it has not been loaded.")
    assert "are not loaded: none seen." in plugin.rdy()


def test_status_follows_a_compaction_to_the_new_id(store):
    plugin = Plugin({"stores": [store("empty")]})
    plugin.after("mcp__rdy__rdy_read", {}, warned("project:d-WATR1"))
    plugin.hooks["post_compaction"](session_id="after", old_session_id=SID)
    assert "not loaded: project:d-WATR1." in plugin.rdy(sid="after")


def test_loads_on_a_server_no_store_names_are_shown(store):
    plugin = Plugin({})
    plugin.after("mcp__notes__rdy_instructions", {"load": ["person:d-AB12C"]})
    text = plugin.rdy()
    assert "Server notes: rulesets loaded in this session, as seen by the plugin: person:d-AB12C." in text
    assert "No cards are shown: the stores setting is not set." in text


def test_a_long_list_is_cut(store):
    text = Plugin({"stores": [store("many")]}).rdy()
    assert "Store beds: 17 cards are pending: Q-00@1 (answer)," in text
    assert "Q-09@1 (answer), and 7 more." in text and "Q-10@1" not in text


@pytest.mark.parametrize("mode", ["fail", "garbage", "hang"])
def test_a_store_that_does_not_answer(store, capsys, mode):
    settings = {"stores": [store(mode), store("empty", "seeds")], "timeout_seconds": 1}
    plugin = Plugin(settings)
    for text in (plugin.rdy(), plugin.status(capsys)):
        assert "Store beds: rdy did not answer." in text
        assert "Store seeds: no cards are pending." in text


def test_the_command_line_status(store, capsys):
    text = Plugin({"stores": [store()]}).status(capsys)
    assert text.split("\n")[:3] == [
        "rdy status.", "Store beds: MCP server rdy.",
        "Store beds: 2 cards are pending: P-abc123@1 (approve), Q-water@1 (answer)."]
    assert "Session" not in text


def test_neither_form_runs_anything_but_pending(store, capsys):
    plugin = Plugin({"stores": [store()]})
    plugin.rdy("approve P-abc123@1")
    plugin.status(capsys)
    words = [json.loads(line)[0] for line in store.log.read_text().splitlines()]
    assert words == [["--json", "pending"]] * 2

