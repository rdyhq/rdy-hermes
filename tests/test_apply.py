"""hermes rdy setup --apply and two doctor rows, with a made-up Hermes whose config
is a dict."""

import argparse
import json
import sys
from types import ModuleType

import pytest

import cli
from test_register import FakeContext, _load_plugin

ADD = ["mcp", "add", "rdy", "--command", "rdy", "--env", "RDY_ACTOR=agent:hermes",
       "--args", "mcp", "--project", "${workspaceFolder}"]
HERMES = "/opt/made-up/hermes"
HOME = "/opt/made-up/profiles/garden"


class World:
    """The plugin's apply module, a terminal, a typed answer and a fake Hermes
    that changes the config the way the real commands do."""

    def __init__(self, monkeypatch, config, answer="yes", tty=True, fail=None, silent=None):
        _load_plugin()
        self.apply = sys.modules["rdy_plugin_under_test.apply"]
        self.plugin_cli = sys.modules["rdy_plugin_under_test.cli"]
        self.config, self.calls, self.asked = config, [], []
        self.fail, self.silent = fail, silent

        module = sys.modules["hermes_cli.config"]
        module.read_raw_config = lambda: json.loads(json.dumps(config))
        launch = ModuleType("hermes_cli.chat_launch")
        launch.hermes_command = lambda args=(): [HERMES]
        monkeypatch.setitem(sys.modules, "hermes_cli.chat_launch", launch)
        self.profile = "garden"
        monkeypatch.setattr(self.plugin_cli, "_profile_name", lambda: self.profile)
        monkeypatch.setattr(self.plugin_cli, "_hermes_home", lambda: HOME)
        monkeypatch.setattr(self.plugin_cli, "_which",
                            lambda program: None if "missing" in program else program)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: tty, raising=False)
        monkeypatch.setattr(sys.stdout, "isatty", lambda: tty, raising=False)

        def typed(prompt=""):
            self.asked.append(prompt)
            if answer is EOFError:
                raise EOFError
            return answer

        monkeypatch.setattr("builtins.input", typed)

        def run(argv, **kwargs):
            assert "shell" not in kwargs and isinstance(argv, list)
            assert argv[0] == HERMES and kwargs["env"]["HERMES_HOME"] == HOME
            prefix = 3 if self.profile == "default" else 1
            assert prefix == 1 or argv[1:3] == ["-p", "default"]
            words = argv[prefix:]
            self.calls.append(words)
            key = " ".join(words[:3])
            if self.fail and self.fail in key:
                return type("Done", (), {"returncode": 1})()
            if not (self.silent and self.silent in key):
                self._change(words)
            return type("Done", (), {"returncode": 0})()

        monkeypatch.setattr(self.apply.subprocess, "run", run)

    def _change(self, words):
        if words[:2] == ["mcp", "add"]:
            self.config.setdefault("mcp_servers", {})[words[2]] = {
                "command": words[4], "enabled": True}
        elif words[:2] == ["config", "set"] and "." in words[2]:
            *path, last = words[2].split(".")
            node = self.config
            for part in path:
                node = node.setdefault(part, {})
            node[last] = json.loads(words[3])

    def run(self, store=None, program="rdy"):
        return self.apply.run(program, "agent:hermes", store)


def test_without_a_terminal_nothing_changes(monkeypatch, capsys, hermes_config):
    world = World(monkeypatch, hermes_config, tty=False)
    assert world.run() == 1
    assert "Run this yourself in a terminal." in capsys.readouterr().out
    assert world.calls == [] and world.asked == [] and hermes_config == {}


@pytest.mark.parametrize("answer", ["", "n", "no", "maybe", "yess", EOFError])
def test_anything_but_yes_changes_nothing(monkeypatch, capsys, hermes_config, answer):
    world = World(monkeypatch, hermes_config, answer=answer)
    assert world.run() == 1
    assert world.asked == ["Make these changes? [y/N] "]
    assert world.calls == [] and "Nothing was changed." in capsys.readouterr().out


def test_yes_runs_the_listed_commands_and_doctor(monkeypatch, capsys, hermes_config):
    world = World(monkeypatch, hermes_config)
    assert world.run() == 0
    assert world.calls == [
        ADD,
        ["config", "set", "RDY_ACTOR", "agent:hermes"],
        ["config", "set", "terminal.env_passthrough", '["RDY_ACTOR"]'],
        ["rdy", "doctor"],
    ]
    out = capsys.readouterr().out
    for number in ("1. Add the MCP server rdy", "2. Set RDY_ACTOR", "3. Add RDY_ACTOR"):
        assert number in out


def test_the_default_profile_is_named_so_a_picked_profile_does_not_take_over(
        monkeypatch, hermes_config):
    world = World(monkeypatch, hermes_config)
    world.profile = "default"
    assert world.run() == 0 and world.calls[-1] == ["rdy", "doctor"]


def test_it_never_touches_plugins_or_approval_settings(monkeypatch, hermes_config):
    world = World(monkeypatch, hermes_config)
    world.run(store="/bin/sh --quiet")
    words = json.dumps(world.calls)
    for never in ("plugins enable", "plugins disable", '"enable"', '"disable"', "approvals"):
        assert never not in words


def test_what_is_there_already_is_kept(monkeypatch, capsys, hermes_config):
    hermes_config.update(
        mcp_servers={"plans": {"command": "rdy", "args": ["mcp"]}},
        terminal={"env_passthrough": "LANG, RDY_ACTOR"})
    world = World(monkeypatch, hermes_config)
    assert world.run() == 0
    assert world.calls == [["config", "set", "RDY_ACTOR", "agent:hermes"], ["rdy", "doctor"]]
    assert "The MCP server plans is there already" in capsys.readouterr().out


def test_names_in_the_passthrough_list_are_kept(monkeypatch, hermes_config):
    hermes_config["terminal"] = {"env_passthrough": ["LANG"]}
    world = World(monkeypatch, hermes_config)
    world.run()
    assert hermes_config["terminal"]["env_passthrough"] == ["LANG", "RDY_ACTOR"]


def test_a_store_folder_is_added_beside_the_others(monkeypatch, hermes_config, tmp_path):
    beds = tmp_path / "beds"
    beds.mkdir()
    other = {"name": "seeds", "command": ["rdy", "--project", "${SEEDS}"]}
    hermes_config["plugins"] = {"entries": {"rdy": {"settings": {"stores": [other]}}}}
    world = World(monkeypatch, hermes_config)
    assert world.run(store=str(beds)) == 0
    assert hermes_config["plugins"]["entries"]["rdy"]["settings"]["stores"] == [
        other, {"name": "beds", "server": "rdy", "command": ["rdy", "--project", str(beds)]}]


def test_a_store_command_replaces_the_store_of_that_name(monkeypatch, capsys, hermes_config):
    hermes_config["plugins"] = {"entries": {"rdy": {"settings": {
        "stores": [{"name": "rdy", "command": ["old"]}]}}}}
    world = World(monkeypatch, hermes_config)
    assert world.run(store="rdy --project '/no such/garden'") == 0
    assert hermes_config["plugins"]["entries"]["rdy"]["settings"]["stores"] == [
        {"name": "rdy", "server": "rdy", "command": ["rdy", "--project", "/no such/garden"]}]
    assert "Replace the store rdy" in capsys.readouterr().out


@pytest.mark.parametrize("store", ["", "'unclosed", "missing-program --x"])
def test_a_store_that_is_neither_changes_nothing(monkeypatch, capsys, hermes_config, store):
    world = World(monkeypatch, hermes_config)
    assert world.run(store=store) == 1
    assert world.calls == [] and world.asked == []
    assert "--store takes a folder" in capsys.readouterr().out


@pytest.mark.parametrize("config, words", [
    ({"terminal": {"env_passthrough": {"a": 1}}}, "env_passthrough"),
    ({"plugins": {"entries": {"rdy": {"settings": {"stores": "beds"}}}}}, "stores setting"),
])
def test_a_setting_of_the_wrong_shape_stops_before_asking(
        monkeypatch, capsys, hermes_config, config, words):
    hermes_config.update(config)
    world = World(monkeypatch, hermes_config)
    assert world.run(store="rdy") == 1
    assert world.calls == [] and words in capsys.readouterr().out


def test_without_rdy_nothing_changes(monkeypatch, capsys, hermes_config):
    world = World(monkeypatch, hermes_config)
    assert world.run(program="missing-rdy") == 1
    assert world.calls == [] and "rdy program not found" in capsys.readouterr().out


@pytest.mark.parametrize("how", ["fail", "silent"])
def test_a_failing_step_stops_and_says_what_was_done(monkeypatch, capsys, hermes_config, how):
    # silent: Hermes's commands can fail and still exit 0.
    world = World(monkeypatch, hermes_config,
                  **{how: "config set terminal.env_passthrough"})
    assert world.run(store="rdy") == 1
    assert [c[:3] for c in world.calls] == [
        ADD[:3], ["config", "set", "RDY_ACTOR"], ["config", "set", "terminal.env_passthrough"]]
    report = capsys.readouterr().out.split("Stopped: a step failed.")[1]
    done, rest = report.split("Failed:")
    failed, left = rest.split("Not done:")
    assert "Add the MCP server" in done and "Set RDY_ACTOR" in done
    assert "env_passthrough" in failed and "Add the store" in left
    assert "The failed step may have changed something. Run hermes rdy doctor to see." in report


def test_a_server_that_was_not_saved_stops_the_run(monkeypatch, capsys, hermes_config):
    world = World(monkeypatch, hermes_config, silent="mcp add")
    assert world.run() == 1
    assert len(world.calls) == 1 and "Done: nothing" in capsys.readouterr().out


def test_a_turned_off_server_is_added_again(monkeypatch, hermes_config):
    hermes_config["mcp_servers"] = {"rdy": {"command": "rdy", "enabled": False}}
    world = World(monkeypatch, hermes_config)
    assert world.run() == 0
    assert world.calls[0] == ADD


# --- the command line ------------------------------------------------------------------


def parse(words):
    parser = argparse.ArgumentParser()
    cli.setup_parser(parser)
    return parser.parse_args(words)


def test_the_command_line_takes_apply_and_store_only_in_full():
    args = parse(["setup", "--apply", "--store", "beds"])
    assert args.apply and args.store == "beds"
    assert not parse(["setup"]).apply
    with pytest.raises(SystemExit):
        parse(["setup", "--appl"])


def test_the_handler_applies_only_with_the_flag(capsys):
    seen = []
    handler = cli.make_handler(lambda: "rdy", apply=lambda s: seen.append(s) or 0)
    handler(parse(["setup"]))
    assert seen == [] and "This writes nothing." in capsys.readouterr().out
    handler(parse(["setup", "--apply", "--store", "beds"]))
    assert seen == ["beds"]
    with pytest.raises(SystemExit):
        handler(parse(["setup", "--store", "beds"]))
    assert seen == ["beds"]


def test_the_registered_handler_refuses_without_a_terminal(monkeypatch, capsys):
    ctx = FakeContext()
    _load_plugin().register(ctx)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    with pytest.raises(SystemExit):
        ctx.commands[0][2](parse(["setup", "--apply"]))
    assert "Run this yourself in a terminal." in capsys.readouterr().out


def test_an_empty_actor_setting_sets_no_rdy_actor(monkeypatch, hermes_config):
    world = World(monkeypatch, hermes_config)
    assert world.apply.run("rdy", "") == 0
    assert world.calls == [
        ["mcp", "add", "rdy", "--command", "rdy", "--args", "mcp", "--project",
         "${workspaceFolder}"],
        ["rdy", "doctor"],
    ]
