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
        monkeypatch.delenv("RDY_ACTOR", raising=False)
        self.fail, self.silent = fail, silent

        module = sys.modules["hermes_cli.config"]
        module.read_raw_config = lambda: json.loads(json.dumps(config))
        launch = ModuleType("hermes_cli.chat_launch")
        launch.hermes_command = lambda args=(): [HERMES]
        monkeypatch.setitem(sys.modules, "hermes_cli.chat_launch", launch)
        self.profile = "garden"
        monkeypatch.setattr(self.plugin_cli, "_profile_name", lambda: self.profile)
        monkeypatch.setattr(self.plugin_cli, "_hermes_home", lambda: HOME)
        # rdy's answer about a folder; a test that needs a project puts its path here.
        self.projects, self.no_answer, self.questions = set(), None, []

        def ask(program, folder, timeout, actor):
            self.questions.append((folder, timeout))
            if self.no_answer:
                return None, self.no_answer
            return folder in self.projects, None

        monkeypatch.setattr(self.plugin_cli, "_ask_project", ask)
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
            entry = {"command": words[4], "enabled": True,
                     "args": words[words.index("--args") + 1:]}
            if "--env" in words:
                name, _, value = words[words.index("--env") + 1].partition("=")
                entry["env"] = {name: value}
            self.config.setdefault("mcp_servers", {})[words[2]] = entry
        elif words[:2] == ["config", "set"] and "." in words[2]:
            *path, last = words[2].split(".")
            node = self.config
            for part in path:
                node = node.setdefault(part, {})
            node[last] = json.loads(words[3])
            if path[:1] == ["mcp_servers"] and last == "enabled":
                node.pop("disabled", None)  # Hermes drops the older key with it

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
    assert ("The failed step may have changed something. Run hermes -p garden rdy doctor "
            "to see.") in report


def test_a_server_that_was_not_saved_stops_the_run(monkeypatch, capsys, hermes_config):
    world = World(monkeypatch, hermes_config, silent="mcp add")
    assert world.run() == 1
    assert len(world.calls) == 1 and "Done: nothing" in capsys.readouterr().out


TURN_ON = ["config", "set", "mcp_servers.rdy.enabled", "true"]
OFF = [{"enabled": False}, {"enabled": "false"}, {"enabled": 0}, {"disabled": True}]


@pytest.mark.parametrize("off", OFF)
def test_a_turned_off_server_is_turned_on_and_keeps_its_settings(
        monkeypatch, capsys, hermes_config, folders, off):
    args = ["mcp", "--project", "${workspaceFolder}"]
    kept = {"command": "rdy", "env": {"RDY_ACTOR": "agent:hermes", "BEDS": "north"},
            "timeout": 77, "tools": {"include": ["rdy_read"]}}
    hermes_config["mcp_servers"] = {"rdy": dict(kept, args=list(args), **off)}
    world = World(monkeypatch, hermes_config)
    world.projects.add(str(folders / "garden"))
    assert world.run() == 0
    assert not any(call[:2] == ["mcp", "add"] for call in world.calls)
    # The path first, while the entry is still off; then one step turns it on.
    assert world.calls[:2] == [
        ["config", "set", "mcp_servers.rdy.args",
         json.dumps(["mcp", "--project", str(folders / "garden")])], TURN_ON]
    assert hermes_config["mcp_servers"]["rdy"] == dict(
        kept, args=["mcp", "--project", str(folders / "garden")], enabled=True)
    listed = capsys.readouterr().out.split("Make these changes?")[0]
    assert "2. Turn the MCP server rdy on. Its other settings stay." in listed
    assert "Add the MCP server" not in listed and "replaces" not in listed


def test_a_server_that_stayed_off_stops_the_run(monkeypatch, capsys, hermes_config):
    hermes_config["mcp_servers"] = {"rdy": {"command": "rdy", "args": ["mcp"], "enabled": False}}
    world = World(monkeypatch, hermes_config, silent="config set mcp_servers.rdy.enabled")
    assert world.run() == 1
    assert world.calls == [TURN_ON] and "Stopped: a step failed." in capsys.readouterr().out


# --- the folder rdy starts in ----------------------------------------------------------


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """garden and beds are projects when a test says so; apply runs in garden."""
    for name in ("garden", "beds"):
        (tmp_path / name).mkdir()
    monkeypatch.chdir(tmp_path / "garden")
    return tmp_path


def add_with(folder):
    """The one mcp add step that writes the project's path itself."""
    return [*ADD[:-1], str(folder)]


def args_sets(world):
    return [call for call in world.calls if call[:2] == ["config", "set"]
            and call[2].startswith("mcp_servers.")]


def test_in_a_project_the_path_goes_into_the_entry(monkeypatch, capsys, hermes_config, folders):
    world = World(monkeypatch, hermes_config)
    world.projects.add(str(folders / "garden"))
    assert world.apply.run("rdy", "agent:hermes", None, 7) == 0
    assert world.questions == [(str(folders / "garden"), 7)]
    assert world.calls == [
        add_with(folders / "garden"),
        ["config", "set", "RDY_ACTOR", "agent:hermes"],
        ["config", "set", "terminal.env_passthrough", '["RDY_ACTOR"]'],
        ["rdy", "doctor"]]
    out = capsys.readouterr().out
    listed = out.split("Make these changes?")[0]
    assert ("1. Add the MCP server rdy to mcp_servers, with the path of this folder after "
            "--project.") in listed
    assert ("starts in that folder for every chat of this profile, wherever the chat is "
            "started.") in listed
    assert "workspaceFolder" not in listed and "config set mcp_servers" not in listed
    assert "2. Set RDY_ACTOR" in listed
    assert ("A running Hermes gateway checks the MCP entries on its own, about once a "
            "minute.") in out
    assert (" ".join(out.split()).count(
        "about once a minute. A chat that you start before the gateway has taken the change up "
        "starts without rdy tools: wait about a minute, or type /reload mcp, and then start a "
        "new chat. A server that failed to start before can wait longer for its next try. Now "
        "the check:")) == 1
    assert out.count("/reload mcp") == 1
    assert "reload-mcp" not in out
    assert "cwd" not in hermes_config.get("terminal", {})


def test_without_a_yes_the_path_is_not_written(monkeypatch, hermes_config, folders):
    world = World(monkeypatch, hermes_config, answer="n")
    world.projects.add(str(folders / "garden"))
    assert world.run() == 1
    assert world.calls == [] and hermes_config == {}


def test_the_store_folder_counts_before_this_folder(monkeypatch, hermes_config, folders):
    world = World(monkeypatch, hermes_config)
    world.projects.update({str(folders / "garden"), str(folders / "beds")})
    assert world.run(store=str(folders / "beds")) == 0
    assert world.calls[0] == add_with(folders / "beds") and args_sets(world) == []
    assert [folder for folder, _ in world.questions] == [str(folders / "beds")]


def test_an_entry_that_is_there_gets_the_path(monkeypatch, hermes_config, folders):
    hermes_config["mcp_servers"] = {"plans": {
        "command": "rdy", "args": ["mcp", "--project=${workspaceFolder}"]}}
    hermes_config["terminal"] = {"cwd": "."}  # not an absolute path: not set
    world = World(monkeypatch, hermes_config)
    world.projects.add(str(folders / "garden"))
    assert world.run() == 0
    assert args_sets(world) == [[
        "config", "set", "mcp_servers.plans.args",
        json.dumps(["mcp", f"--project={folders / 'garden'}"])]]
    assert not any(call[:2] == ["mcp", "add"] for call in world.calls)
    assert hermes_config["mcp_servers"]["plans"]["args"] == [
        "mcp", f"--project={folders / 'garden'}"]


def test_an_add_that_did_not_keep_the_path_stops_the_run(
        monkeypatch, capsys, hermes_config, folders):
    world = World(monkeypatch, hermes_config)
    world.projects.add(str(folders / "garden"))
    change = world._change

    def other_args(words):
        change(words)
        if words[:2] == ["mcp", "add"]:
            hermes_config["mcp_servers"]["rdy"]["args"] = ["mcp"]

    world._change = other_args
    assert world.run() == 1
    assert len(world.calls) == 1 and "Stopped: a step failed." in capsys.readouterr().out


@pytest.mark.parametrize("why", ["not a project", "no answer", "store is not a project"])
def test_without_a_known_project_the_step_is_printed(
        monkeypatch, capsys, hermes_config, folders, why):
    world = World(monkeypatch, hermes_config)
    store = None
    if why == "no answer":
        world.no_answer = "no answer within 5 seconds"
    if why == "store is not a project":
        world.projects.add(str(folders / "garden"))
        store = str(folders / "beds")
    assert world.run(store=store) == 0
    assert world.calls[0] == ADD and args_sets(world) == []
    listed = capsys.readouterr().out.split("Make these changes?")[0]
    assert "Set the folder rdy starts in yourself." in listed
    assert "Then type /reload mcp in a session." in listed
    assert "hermes -p garden config set terminal.cwd /path/to/project" in listed
    assert "Chats from messaging platforms then also start their terminal there" in listed
    assert ("no answer within 5 seconds" if why == "no answer" else "rdy could not open") in listed


@pytest.mark.parametrize("config, note", [
    ({"terminal": {"cwd": "/opt/made-up/shed"}}, "terminal.cwd is set already."),
    ({"mcp_servers": {"rdy": {"command": "rdy", "args": ["mcp", "--project", "/opt/made-up/shed"]}}},
     "has a project's path already."),
    ({"mcp_servers": {"rdy": {"command": "rdy", "args": ["mcp", "--project", "shed"]}}},
     "its arguments stay as they are."),
    ({"terminal": {"cwd": "/opt/made-up/shed"},
      "mcp_servers": {"rdy": {"command": "rdy", "args": ["mcp"]}}},
     "its arguments stay as they are."),
])
def test_what_the_person_set_is_not_overwritten(
        monkeypatch, capsys, hermes_config, folders, config, note):
    hermes_config.update(json.loads(json.dumps(config)))
    world = World(monkeypatch, hermes_config)
    world.projects.add(str(folders / "garden"))
    assert world.run() == 0
    assert not any("mcp_servers.rdy.args" in call for call in world.calls)
    out = capsys.readouterr().out
    assert note in out
    if "mcp_servers" in config:
        assert hermes_config["mcp_servers"] == config["mcp_servers"]
        assert "rdy starts in that folder" not in out
    if "terminal" in config:
        assert hermes_config["terminal"]["cwd"] == "/opt/made-up/shed"


@pytest.mark.parametrize("cwd", [None, "/opt/made-up/shed"])
def test_an_entry_without_the_workspace_reference_is_changed_by_hand(
        monkeypatch, capsys, hermes_config, folders, cwd):
    hermes_config["mcp_servers"] = {"plans": {"command": "rdy", "args": ["mcp"]}}
    if cwd:
        hermes_config["terminal"] = {"cwd": cwd}
    world = World(monkeypatch, hermes_config)
    assert world.run() == 0
    listed = capsys.readouterr().out.split("Make these changes?")[0]
    assert ("\nThe MCP server plans has no '${workspaceFolder}' after --project, so its arguments "
            "stay as they are.\nPut --project and the project's own path in its args in "
            "config.yaml yourself. Then type /reload mcp in a session.\n") in listed
    assert "Do one of these" not in listed and "config set terminal.cwd" not in listed


# --- RDY_ACTOR in the environment already, and nothing to change ----------------------


def complete(hermes_config):
    hermes_config.update(
        mcp_servers={"rdy": {"command": "rdy", "args": ["mcp", "--project", "/opt/made-up/shed"],
                             "env": {"RDY_ACTOR": "agent:hermes"}}},
        terminal={"env_passthrough": ["RDY_ACTOR"]})


HERE_ALREADY = "RDY_ACTOR=agent:hermes is in this profile's environment already."


def test_with_nothing_to_change_it_asks_nothing_and_checks(monkeypatch, capsys, hermes_config):
    complete(hermes_config)
    world = World(monkeypatch, hermes_config, answer=EOFError)
    monkeypatch.setenv("RDY_ACTOR", "agent:hermes")
    assert world.run() == 0
    assert world.asked == [] and world.calls == [["rdy", "doctor"]]
    out = capsys.readouterr().out
    assert HERE_ALREADY in out and "Nothing needs changing" in out and "Now the check:" in out
    for never in ("will make these changes", "All changes are made", "Nothing was changed",
                  "Set RDY_ACTOR", "/reload mcp"):
        assert never not in out


def test_with_nothing_to_change_it_returns_the_checks_status(monkeypatch, hermes_config):
    complete(hermes_config)
    world = World(monkeypatch, hermes_config, fail="rdy doctor")
    monkeypatch.setenv("RDY_ACTOR", "agent:hermes")
    assert world.run() == 1 and world.asked == []


@pytest.mark.parametrize("value", [None, "", "agent:gardener"])
def test_another_value_in_the_environment_is_set(monkeypatch, capsys, hermes_config, value):
    complete(hermes_config)
    world = World(monkeypatch, hermes_config)
    if value is not None:
        monkeypatch.setenv("RDY_ACTOR", value)
    assert world.run() == 0
    assert world.asked == ["Make these changes? [y/N] "]
    assert world.calls == [["config", "set", "RDY_ACTOR", "agent:hermes"], ["rdy", "doctor"]]
    out = capsys.readouterr().out
    assert "1. Set RDY_ACTOR=agent:hermes" in out and HERE_ALREADY not in out


def test_a_turned_off_server_keeps_the_persons_path(monkeypatch, hermes_config, folders):
    args = ["mcp", "--project", "/opt/made-up/shed"]
    hermes_config["mcp_servers"] = {"rdy": {"command": "rdy", "args": args, "enabled": False}}
    world = World(monkeypatch, hermes_config)
    world.projects.add(str(folders / "garden"))
    assert world.run() == 0
    assert hermes_config["mcp_servers"]["rdy"] == {
        "command": "rdy", "args": args, "enabled": True}
    assert world.calls[0] == TURN_ON and args_sets(world) == [TURN_ON]


def test_after_apply_doctor_can_say_all_set(monkeypatch, hermes_config, folders):
    hermes_config["plugins"] = {"enabled": ["rdy"]}
    world = World(monkeypatch, hermes_config)
    world.projects.add(str(folders / "garden"))
    assert world.run() == 0
    monkeypatch.setenv("RDY_ACTOR", "agent:hermes")
    # The made-up Hermes stands in for every subprocess.run, so the version is given.
    monkeypatch.setattr(world.plugin_cli, "_rdy_version", lambda program: (0, 54, 0))
    lines, code = world.plugin_cli.doctor_lines(world.plugin_cli.gather_facts("rdy"))
    assert code == 0 and lines[-1] == "All set. The agent can use rdy."
    assert any("--project's folder in the server's arguments is an rdy project" in line
               for line in lines)


@pytest.mark.parametrize("name", ["beds-${HOME}", "beds\nnorth", "beds\u00a0north"])
def test_a_path_that_hermes_would_not_keep_is_not_written(
        monkeypatch, capsys, hermes_config, folders, name):
    (folders / name).mkdir()
    monkeypatch.chdir(folders / name)
    world = World(monkeypatch, hermes_config)
    world.projects.add(str(folders / name))
    assert world.run() == 0
    assert world.calls[0] == ADD and args_sets(world) == []
    listed = capsys.readouterr().out.split("Make these changes?")[0]
    assert "The path of this folder cannot be written into the entry." in listed
    assert "Set the folder rdy starts in yourself." in listed


@pytest.mark.parametrize("profile, hermes", [("garden", "hermes -p garden"), ("default", "hermes")])
def test_the_listed_commands_name_the_profile(
        monkeypatch, capsys, hermes_config, folders, profile, hermes):
    hermes_config["mcp_servers"] = {"rdy": {
        "command": "rdy", "args": ["mcp", "--project", "${workspaceFolder}"], "enabled": False}}
    world = World(monkeypatch, hermes_config, answer="n")
    world.profile = profile
    world.projects.add(str(folders / "garden"))
    assert world.run() == 1
    listed = capsys.readouterr().out.split("Make these changes?")[0].splitlines()
    commands = [line.strip() for line in listed if line.startswith("   hermes")]
    assert len(commands) == 4
    assert all(line.startswith((f"{hermes} config set ", f"{hermes} mcp add ")) for line in commands)


def test_a_missing_hermes_program_names_the_profile(monkeypatch, capsys, hermes_config):
    world = World(monkeypatch, hermes_config)
    monkeypatch.setitem(sys.modules, "hermes_cli.chat_launch", None)
    monkeypatch.setattr(world.apply.shutil, "which", lambda name: None)
    assert world.run() == 1
    assert "Use hermes -p garden rdy setup and add the lines yourself." in capsys.readouterr().out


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
