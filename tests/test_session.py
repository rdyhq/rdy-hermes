"""The hooks that act while a session runs: pairing, also through Hermes's
tool_call wrapper, the kungfu note, the compaction note, the reminder after a
resume, and both skills' words about kungfu."""

import json
import logging
import sys

import pytest

from test_register import ROOT, FakeContext, _load_plugin

SID = "20260101_090000_abc123"
CALL = "call_1"


class Plugin:
    """The registered plugin, its hooks by name."""

    def __init__(self, settings=None, child=False):
        module = _load_plugin()
        self.ctx = FakeContext(settings)
        self.ctx.child = child
        module.register(self.ctx)
        self.hooks = dict(self.ctx.hooks)
        ((_, self.section, _),) = self.ctx.sections

    def pre(self, tool, args, sid=SID):
        return self.hooks["pre_tool_call"](tool_name=tool, args=args, session_id=sid, task_id="t")

    def result(self, tool="terminal", result='{"result": "done"}', sid=SID, call=CALL, **kwargs):
        return self.hooks["transform_tool_result"](
            tool_name=tool, args={}, result=result, session_id=sid, tool_call_id=call, **kwargs)

    def turn(self, sid=SID, first=False, platform="cli"):
        return self.hooks["pre_llm_call"](
            session_id=sid, is_first_turn=first, platform=platform, user_message="hello")

    def compact(self, sid=SID, old=""):
        self.hooks["post_compaction"](session_id=sid, old_session_id=old, kind="summarize")

    def loaded(self, ids, tool="mcp__rdy__rdy_instructions", sid=SID, status="ok"):
        self.hooks["post_tool_call"](
            tool_name=tool, args={"load": ids}, session_id=sid, status=status, result="{}")


@pytest.fixture(autouse=True)
def rdy_server(hermes_config):
    hermes_config["mcp_servers"] = {
        name: {"command": "rdy", "args": ["mcp", "--project", "x"]} for name in ("rdy", "notes")}


def wrapped(*calls):
    return {"calls": [{"name": name, "arguments": arguments} for name, arguments in calls]}


# --- pairing ---------------------------------------------------------------------


@pytest.mark.parametrize("tool", ["rdy_session", "mcp__rdy__rdy_session", "mcp__docs__rdy_session"])
@pytest.mark.parametrize("given", [{}, {"harness_session": "a-copied-parent-id"}])
def test_pairing_always_sets_this_session(tool, given):
    result = Plugin().pre(tool, {"actor": "agent:hermes", **given})
    assert result == {"action": "modify", "args": {"harness_session": SID}}


@pytest.mark.parametrize("tool", ["mcp__rdy__rdy_read", "mcp__rdy__rdy_session_list",
                                  "my_rdy_session", "terminal"])
def test_pairing_only_for_rdy_session(tool):
    assert Plugin().pre(tool, {}) is None


@pytest.mark.parametrize("sid", ["", None, "a\nb", "x" * 257, 7])
def test_pairing_without_a_usable_session_id(sid):
    assert Plugin().pre("mcp__rdy__rdy_session", {}, sid=sid) is None


def test_no_pairing_for_a_delegated_child():
    assert Plugin(child=True).pre("mcp__rdy__rdy_session", {}) is None
    assert Plugin(child=True).pre("tool_call", wrapped(("mcp__rdy__rdy_session", {}))) is None


def test_no_pairing_for_a_session_whose_section_was_a_subagents():
    plugin = Plugin()
    plugin.section({"session_id": SID, "platform": "subagent"})
    assert plugin.pre("mcp__rdy__rdy_session", {}) is None


def test_pairing_inside_the_tool_call_wrapper():
    args = wrapped(("mcp__rdy__rdy_read", {"id": "D-1"}),
                   ("mcp__rdy__rdy_session", {"actor": "agent:hermes", "harness_session": "old"}))
    assert Plugin().pre("tool_call", args) == {"action": "modify", "args": wrapped(
        ("mcp__rdy__rdy_read", {"id": "D-1"}),
        ("mcp__rdy__rdy_session", {"actor": "agent:hermes", "harness_session": SID}))}


def test_pairing_inside_the_single_shape_and_json_text():
    single = {"name": "mcp__rdy__rdy_session", "arguments": '{"actor": "agent:hermes"}'}
    assert Plugin().pre("tool_call", single) == {"action": "modify", "args": {
        "arguments": {"actor": "agent:hermes", "harness_session": SID}}}
    text = {"calls": json.dumps([{"name": "mcp__rdy__rdy_session", "arguments": {}}])}
    assert Plugin().pre("tool_call", text)["args"] == wrapped(
        ("mcp__rdy__rdy_session", {"harness_session": SID}))


@pytest.mark.parametrize("args", [
    {}, {"calls": []}, {"calls": "not json"}, wrapped(("mcp__rdy__rdy_read", {})),
    wrapped(("mcp__rdy__rdy_session", "not json")),
])
def test_wrapper_without_a_readable_rdy_session_is_left_alone(args):
    assert Plugin().pre("tool_call", args) is None


def test_pre_tool_call_reads_no_settings_and_runs_nothing(monkeypatch):
    plugin = Plugin()
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("ran a program"))
    monkeypatch.setattr(plugin.ctx, "get_config", lambda *a: pytest.fail("read the settings"))
    monkeypatch.setattr(sys.modules["hermes_cli.config"], "load_config",
                        lambda: pytest.fail("read the config"))
    assert plugin.pre("mcp__rdy__rdy_session", {})


# --- the kungfu note ------------------------------------------------------------------

WARNING = json.dumps({"result": json.dumps({"warnings": [
    {"code": "W_KUNGFU", "message": "This call has no kungfu value: load the rules."}]})})


def test_kungfu_note_follows_the_result():
    note = Plugin().result("mcp__rdy__rdy_overview", WARNING)
    assert note.startswith(WARNING + "\n\nrdy plugin note: if this tool's parameters do not list kungfu, "
                           "this warning is expected and you can go on.")
    assert note.endswith("unless you no longer have their text.")


def test_note_goes_in_front_of_a_long_result():
    long = WARNING + " " * 9000
    note = Plugin().result("mcp__rdy__rdy_instructions", long)
    assert note.startswith("rdy plugin note:") and note.endswith(long)


@pytest.mark.parametrize("tool,result", [
    ("terminal", WARNING), ("read_file", WARNING), ("mcp__other__rdy_read", WARNING),
    ("mcp__rdy__search", WARNING),
    ("mcp__rdy__rdy_read", '{"warnings": [{"code": "W_X", "message": "not loaded"}]}'),
    ("mcp__rdy__rdy_read", {"not": "a string"}),
])
def test_no_kungfu_note(tool, result):
    assert Plugin().result(tool, result) is None


def test_a_call_from_a_script_or_a_batch_entry_is_untouched():
    plugin = Plugin()
    plugin.compact()
    assert plugin.result("mcp__rdy__rdy_read", WARNING, call="") is None
    assert plugin.result("mcp__rdy__rdy_read", WARNING, call="call_1#2") is None
    assert "just shortened" in plugin.result()  # the note was kept for the model


# --- after a compaction ------------------------------------------------------------

NOTE = ("rdy: this conversation was just shortened, so the rules you loaded from rdy may be "
        "gone. If you no longer have their full text, call rdy_instructions again before your "
        "next action, once on each rdy server you use")


def test_compaction_note_once_on_the_next_result():
    plugin = Plugin()
    plugin.compact()
    assert plugin.result(sid="another-session") is None
    assert plugin.result() == '{"result": "done"}\n\n' + NOTE + "."
    assert plugin.result() is None


def test_compaction_note_on_the_next_turn_when_no_tool_ran():
    plugin = Plugin()
    plugin.section({"session_id": SID})
    plugin.compact()
    assert plugin.turn() == {"context": NOTE + "."}
    assert plugin.turn() is None and plugin.result() is None


def test_compaction_note_names_what_was_loaded_and_the_setting():
    plugin = Plugin({"load": ["person:d-AB12C"]})
    plugin.loaded(["project:d-BEDS1", "person:d-AB12C"])
    plugin.loaded(["project:d-SEED1"])
    plugin.loaded(["project:d-FAXED"], status="error")
    plugin.loaded(["project:d-BRAKE"], status="blocked")
    plugin.loaded(["project:d-FAR01"], sid="another-session")
    plugin.loaded(["project:d-NXT01"], tool="mcp__rdy__rdy_read")
    plugin.compact()
    assert plugin.result().endswith(
        NOTE + ", with these rulesets in its load argument: project:d-BEDS1, person:d-AB12C, project:d-SEED1.")


def test_compaction_note_with_only_the_setting():
    plugin = Plugin({"load": ["person:d-AB12C"]})
    plugin.compact()
    assert plugin.result().endswith(", with these rulesets in its load argument: person:d-AB12C.")


def test_loads_are_kept_for_each_server():
    plugin = Plugin({"load": ["person:d-AB12C"]})
    plugin.loaded(["project:d-BEDS1"])
    plugin.loaded(["project:d-PATHS"], tool="mcp__notes__rdy_instructions")
    plugin.compact()
    assert plugin.result().endswith(
        "argument: project:d-BEDS1 (on mcp__rdy__); project:d-PATHS (on mcp__notes__); person:d-AB12C.")


def test_a_load_through_the_wrapper_is_recorded():
    plugin = Plugin()
    plugin.hooks["post_tool_call"](
        tool_name="tool_call", session_id=SID, status="ok",
        args=wrapped(("mcp__rdy__rdy_instructions", {"load": ["project:d-BEDS1"]})))
    plugin.compact()
    assert "argument: project:d-BEDS1." in plugin.result()


def test_compaction_that_changes_the_id_carries_the_loads():
    plugin = Plugin()
    plugin.loaded(["project:d-BEDS1"])
    plugin.compact()  # not delivered before the id changes
    plugin.compact(sid="new-id", old=SID)
    assert plugin.result() is None
    assert "argument: project:d-BEDS1." in plugin.result(sid="new-id")


def test_an_rdy_instructions_call_clears_the_note():
    plugin = Plugin()
    plugin.section({"session_id": SID})
    plugin.compact()
    assert plugin.result("mcp__rdy__rdy_instructions", status="ok") is None
    assert plugin.result() is None and plugin.turn() is None


def test_a_failed_rdy_instructions_call_still_gets_the_note():
    plugin = Plugin()
    plugin.compact()
    assert "just shortened" in plugin.result("mcp__rdy__rdy_instructions", status="error")


# --- after a resume or a branch -------------------------------------------------------

RESUMED = ("rdy: this Hermes session was resumed or branched. Before your next tool call, repeat "
           "step 1 of the rdy rules: call rdy_instructions on each rdy server you use. Only if rdy "
           "answers that no session is open (E_NO_SESSION), call rdy_session with your actor and "
           "run, then repeat step 1; the plugin adds the new session id. If rdy_session answers "
           "that the connection is already bound to another actor or run, do not call it again; "
           "repeat step 1.")


def test_reminder_once_for_a_session_this_process_did_not_build():
    plugin = Plugin()
    assert plugin.turn() == {"context": RESUMED}
    assert plugin.turn() is None


def test_no_reminder_after_the_section_was_built():
    plugin = Plugin()
    plugin.section({"session_id": SID})
    assert plugin.turn() is None


def test_no_reminder_on_a_first_turn_or_for_a_subagent():
    assert Plugin().turn(first=True) is None
    assert Plugin().turn(platform="subagent") is None


def test_no_reminder_without_an_rdy_server(hermes_config):
    hermes_config.clear()
    assert Plugin().turn() is None


# --- failures ---------------------------------------------------------------------


def test_a_failing_hook_adds_nothing_and_warns_once(caplog, monkeypatch):
    plugin = Plugin()

    def broken(*args):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(plugin.ctx, "get_config", broken)
    plugin.compact()
    for _ in range(2):
        assert plugin.turn() is None
        assert plugin.result("mcp__rdy__rdy_read", WARNING) is None
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == ["W_HOOK_UNAVAILABLE: rdy session: no note added (RuntimeError)"]


def test_the_compaction_note_leaves_out_ids_no_store_knows(store_of):
    plugin = Plugin({"stores": [store_of("docs")], "load": ["person:d-AB12C", "person:d-ZZZZZ"]})
    plugin.section({"session_id": SID})
    plugin.compact()
    assert plugin.result().endswith(", with these rulesets in its load argument: person:d-AB12C.")
    plugin.compact(sid="new-id", old=SID)
    assert plugin.result(sid="new-id").endswith("load argument: person:d-AB12C.")


def test_the_compaction_note_sends_an_id_to_the_server_that_knows_it(store_of):
    plugin = Plugin({"stores": [store_of("rdy", "project:d-D0CS1"),
                                store_of("notes", "project:d-N0TE1")],
                     "load": ["project:d-D0CS1", "project:d-N0TE1"]})
    plugin.section({"session_id": SID})
    plugin.compact()
    assert plugin.result().endswith(
        "argument: project:d-D0CS1 (on mcp__rdy__); project:d-N0TE1 (on mcp__notes__).")


def test_the_compaction_note_names_the_server_when_only_one_knows_the_id(store_of):
    plugin = Plugin({"stores": [store_of("rdy", "project:d-D0CS1"), store_of("notes")],
                     "load": ["project:d-D0CS1"]})
    plugin.section({"session_id": SID})
    plugin.compact()
    assert plugin.result().endswith("argument: project:d-D0CS1 (on mcp__rdy__).")


@pytest.fixture
def store_of(tmp_path):
    """A made-up store whose menu knows person:d-AB12C and the ids given."""
    script = tmp_path / "menu.py"
    script.write_text(
        "import json, sys\n"
        "ids = sys.argv[1].split(',')\n"
        "print(json.dumps({'menu': [{'id': i, 'required': True} for i in ids]}))\n")

    def make(name, *ids):
        known = ",".join(["person:d-AB12C", *ids])
        return {"name": name, "server": name,
                "command": [sys.executable, str(script), known]}

    return make


# --- the skills ---------------------------------------------------------------------

KUNGFU = ("Hermes refuses a kungfu value in a tool_call when the tool's parameters do not list "
          "it. Leave it out then, and go on when a reply warns that a call has no kungfu value.")


def skill_text(skill):
    return " ".join((ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8").split())


@pytest.mark.parametrize("skill", ["start", "loop"])
def test_a_skill_passes_kungfu_only_when_the_tool_lists_it(skill):
    text = skill_text(skill)
    assert KUNGFU in text
    assert "rdy's own instructions say what you may do; call `rdy_instructions`." in text
    assert "Never pass a kungfu" not in text and "W_KUNGFU" not in text


def test_the_skills_follow_the_order_of_the_system_prompt():
    assert ("1. If you have not loaded rdy's rules in this conversation, follow the numbered rdy "
            "steps in the system prompt. Without them, call `rdy_instructions` once, with `load` "
            "set to the rulesets your task needs. Only if rdy answers `E_NO_SESSION`, call "
            "`rdy_session`, then call `rdy_instructions` again.") in skill_text("loop")
    start = skill_text("start")
    assert "4. Follow the numbered rdy steps in the system prompt to load the rules." in start
    assert "Call `rdy_instructions`" not in start
