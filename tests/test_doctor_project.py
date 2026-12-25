"""hermes rdy doctor and the folder rdy starts in, with a made-up rdy program.

The made-up rdy takes a folder named garden as a project, does not answer for one
named pond, fails for one named gate as rdy does for a project it cannot start,
and refuses every other folder."""

from types import SimpleNamespace

import pytest

import cli

FAKE_RDY = """#!/bin/sh
if [ "$1" = "--version" ]; then echo "rdy 0.54.0"; exit 0; fi
echo "$*" >> "$0.calls"
case "$2" in
  */garden) echo '{"items": []}' ;;
  */pond) exec sleep 30 ;;
  */gate) echo 'E_DAEMON_START' >&2; exit 3 ;;
  *) exit 1 ;;
esac
"""


@pytest.fixture
def world(tmp_path, monkeypatch, hermes_config):
    """Four folders, the made-up rdy, and a setup with terminal.cwd not set."""
    for name in ("garden", "shed", "pond", "gate"):
        (tmp_path / name).mkdir()
    program = tmp_path / "rdy"
    program.write_text(FAKE_RDY)
    program.chmod(0o755)
    hermes_config.update({
        "mcp_servers": {"rdy": {
            "command": "rdy", "args": ["mcp", "--project", "${workspaceFolder}"],
            "env": {"RDY_ACTOR": "agent:hermes"}}},
        "terminal": {"env_passthrough": ["RDY_ACTOR"]},
        "plugins": {"enabled": ["rdy"]},
    })
    monkeypatch.setenv("RDY_ACTOR", "agent:hermes")
    monkeypatch.chdir(tmp_path / "garden")
    return SimpleNamespace(root=tmp_path, program=str(program), config=hermes_config)


def doctor(world, capsys, **options):
    """(the lines, the exit code) of hermes rdy doctor."""
    handler = cli.make_handler(lambda: world.program, **options)
    try:
        code = handler(SimpleNamespace(rdy_command="doctor"))
    except SystemExit as stop:
        code = stop.code
    return capsys.readouterr().out.splitlines(), code


def rows(lines, kind):
    return [line.split(None, 1)[1] for line in lines if line.startswith(f"  {kind:<8} ")]


def set_cwd(world, value):
    world.config["terminal"]["cwd"] = str(value)


def set_project(world, *words):
    world.config["mcp_servers"]["rdy"]["args"] = ["mcp", *words]


ALL_SET = "All set. The agent can use rdy."
NO_CWD = "terminal.cwd is not set: the Hermes gateway that runs your chats starts rdy in"
MAY_NOT = "terminal.cwd is not set, so rdy may not start in your project"
HERE_REFUSED = "rdy could not open the folder doctor runs in as a project"


# --- terminal.cwd set ------------------------------------------------------------------


def test_terminal_cwd_that_is_a_project(world, capsys, monkeypatch):
    set_cwd(world, world.root / "garden")
    monkeypatch.chdir(world.root / "shed")
    lines, code = doctor(world, capsys)
    assert "terminal.cwd's folder is an rdy project" in rows(lines, "ok")
    assert lines[-1] == ALL_SET and code == 0
    assert NO_CWD not in rows(lines, "warn")
    calls = (world.root / "rdy.calls").read_text().splitlines()
    assert calls == [f"--project {world.root / 'garden'} --json pending"]


def test_terminal_cwd_that_is_not_a_project(world, capsys):
    set_cwd(world, world.root / "shed")
    lines, code = doctor(world, capsys)
    assert "rdy could not open terminal.cwd's folder as a project" in rows(lines, "missing")
    assert ("           Run rdy status in that folder to see why. No project there yet? Run rdy "
            "init there, or set terminal.cwd to a project.") in lines
    assert "1 to fix." in lines and ALL_SET not in lines and code == 1
    assert str(world.root) not in "\n".join(lines)  # never prints a value


def test_terminal_cwd_under_the_home_folder(world, capsys, monkeypatch):
    monkeypatch.setenv("HOME", str(world.root))
    set_cwd(world, "~/garden")
    lines, _ = doctor(world, capsys)
    assert "terminal.cwd's folder is an rdy project" in rows(lines, "ok")


@pytest.mark.parametrize("value", ["", ".", "auto", "cwd", "beds/one"])
def test_a_terminal_cwd_that_is_no_absolute_path_counts_as_not_set(world, capsys, value):
    set_cwd(world, value)
    lines, _ = doctor(world, capsys)
    assert "the folder doctor runs in is an rdy project" in rows(lines, "ok")


# --- terminal.cwd not set --------------------------------------------------------------


def test_the_folder_doctor_runs_in_is_a_project(world, capsys):
    lines, code = doctor(world, capsys)
    assert "the folder doctor runs in is an rdy project" in rows(lines, "ok")
    assert NO_CWD in rows(lines, "warn")
    assert ALL_SET not in lines and code == 0
    assert lines[-1] == f"Nothing is missing, but {MAY_NOT}."


def test_the_folder_doctor_runs_in_is_not_a_project(world, capsys, monkeypatch):
    monkeypatch.chdir(world.root / "shed")
    lines, code = doctor(world, capsys)
    assert HERE_REFUSED in rows(lines, "warn") and NO_CWD in rows(lines, "warn")
    assert "does not start for a chat" not in "\n".join(lines)
    assert ALL_SET not in lines and code == 0
    assert lines[-1] == f"Nothing is missing, but {HERE_REFUSED}; {MAY_NOT}."


def test_the_warning_names_both_ways_out(world, capsys):
    lines, _ = doctor(world, capsys)
    text = " ".join(" ".join(lines).split())
    assert "its own folder, usually your home folder, not in the folder of the chat." in text
    assert "Set terminal.cwd in config.yaml to the project's folder" in text
    assert "in place of '${workspaceFolder}' in the MCP entry" in text


# --- rdy does not answer ---------------------------------------------------------------


@pytest.mark.parametrize("where, subject", [
    ("terminal_cwd", "terminal.cwd's folder"),
    ("here", "the folder doctor runs in"),
    ("entry", "--project's folder in the server's arguments"),
])
def test_rdy_does_not_answer_in_time(world, capsys, monkeypatch, where, subject):
    pond = world.root / "pond"
    if where == "terminal_cwd":
        set_cwd(world, pond)
    elif where == "here":
        monkeypatch.chdir(pond)
    else:
        set_project(world, "--project", str(pond))
    lines, code = doctor(world, capsys, timeout=lambda: 1)
    assert (f"not known whether {subject} is an rdy project: no answer within 1 seconds"
            in rows(lines, "warn"))
    assert ALL_SET not in lines and code == 0
    also = f"; {MAY_NOT}" if where == "here" else ""
    assert lines[-1] == (f"Nothing is missing, but it is not known whether {subject} is an rdy "
                         f"project{also}.")


# --- rdy fails for another reason ------------------------------------------------------


@pytest.mark.parametrize("where, subject, kind", [
    ("terminal_cwd", "terminal.cwd's folder", "missing"),
    ("here", "the folder doctor runs in", "warn"),
    ("entry", "--project's folder in the server's arguments", "missing"),
])
def test_a_failure_is_not_called_not_a_project(world, capsys, monkeypatch, where, subject, kind):
    gate = world.root / "gate"
    if where == "terminal_cwd":
        set_cwd(world, gate)
    elif where == "here":
        monkeypatch.chdir(gate)
    else:
        set_project(world, "--project", str(gate))
    lines, _ = doctor(world, capsys)
    assert f"rdy could not open {subject} as a project" in rows(lines, kind)
    assert "is not an rdy project" not in "\n".join(lines)
    assert ALL_SET not in lines


# --- the last line ---------------------------------------------------------------------


def test_the_last_lines_name_what_is_missing_and_what_is_not_known(world, capsys, monkeypatch):
    monkeypatch.chdir(world.root / "shed")
    world.config["plugins"] = {}
    lines, code = doctor(world, capsys)
    assert code == 1 and "1 to fix." in lines
    assert lines[-1] == f"Also not right: {HERE_REFUSED}; {MAY_NOT}."


def test_the_last_line_names_the_project_and_the_empty_actor(world, capsys, monkeypatch):
    monkeypatch.chdir(world.root / "shed")
    lines, _ = doctor(world, capsys, actor="")
    assert lines[-1] == (
        f"Nothing is missing, but {HERE_REFUSED}; {MAY_NOT}; the actor "
        "setting is empty: rdy takes a terminal command without RDY_ACTOR as yours.")


# --- the project's own path in the MCP entry -------------------------------------------


@pytest.mark.parametrize("form", ["two words", "one word"])
def test_a_project_path_in_the_mcp_entry(world, capsys, monkeypatch, form):
    garden = str(world.root / "garden")
    set_project(world, *(["--project", garden] if form == "two words" else [f"--project={garden}"]))
    monkeypatch.chdir(world.root / "shed")
    lines, code = doctor(world, capsys)
    assert "--project's folder in the server's arguments is an rdy project" in rows(lines, "ok")
    assert rows(lines, "missing") == [] and rows(lines, "warn") == []
    assert "workspaceFolder" not in "\n".join(lines) and "terminal.cwd" not in "\n".join(lines)
    assert lines[-1] == ALL_SET and code == 0


def test_a_path_in_the_mcp_entry_that_is_not_a_project(world, capsys):
    set_project(world, "--project", str(world.root / "shed"))
    lines, code = doctor(world, capsys)
    assert ("rdy could not open --project's folder in the server's arguments as a project"
            in rows(lines, "missing"))
    assert ("           Run rdy status in that folder to see why. No project there yet? Run rdy "
            "init there, or put a project's path after --project in the MCP entry.") in lines
    assert ALL_SET not in lines and code == 1


@pytest.mark.parametrize("value", ["", "garden", "/beds/${workspaceFolderBasename}"])
def test_other_project_arguments_are_still_missing(world, capsys, value):
    set_project(world, "--project", value)
    lines, code = doctor(world, capsys)
    assert "--project '${workspaceFolder}' kept in the server's arguments" in rows(lines, "missing")
    assert code == 1


# --- the fix lines name the profile ----------------------------------------------------


@pytest.mark.parametrize("profile, hermes", [
    ("garden", "hermes -p garden"), ("default", "hermes"), (None, "hermes")])
def test_the_fix_lines_name_the_profile(world, capsys, monkeypatch, profile, hermes):
    monkeypatch.setattr(cli, "_profile_name", lambda: profile)
    monkeypatch.delenv("RDY_ACTOR")
    world.config.clear()
    lines, code = doctor(world, capsys)
    text = "\n".join(lines)
    assert code == 1
    assert f"Run {hermes} rdy setup and add the line it prints." in text
    assert f"Add the .env line that {hermes} rdy setup prints" in text
    assert f"({hermes} rdy setup shows how)" in text
    assert f"Run {hermes} plugins enable rdy, then start a new session." in text
    other = ("hermes rdy", "hermes plugins") if hermes != "hermes" else ("hermes -p",)
    assert not any(words in text for words in other)


def test_the_other_fix_lines_name_the_profile_too(world, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_profile_name", lambda: "garden")
    world.config["mcp_servers"]["rdy"]["enabled"] = False
    lines, _ = doctor(world, capsys)
    assert "rdy MCP server entry is turned off" in rows(lines, "missing")
    assert ("           Hermes turns an entry off when its first check fails. Run hermes -p garden "
            "rdy setup --apply inside an rdy project: it turns the entry on and keeps its other "
            "settings.") in lines
    assert "enabled: false" not in "\n".join(lines)
    world.program = str(world.root / "no-rdy")
    lines, _ = doctor(world, capsys)
    assert "then run hermes -p garden rdy doctor again." in "\n".join(lines)


@pytest.mark.parametrize("name, actor, value", [
    ("rdy", "agent:hermes", "agent:hermes"),
    ("plans", "agent:hermes", "agent:hermes"),
    ("rdy", "agent:gardener", "<the actor setting>"),
])
def test_an_entry_without_rdy_actor_gets_a_fix_that_adds_only_the_name(
        world, capsys, monkeypatch, name, actor, value):
    monkeypatch.setattr(cli, "_profile_name", lambda: "garden")
    monkeypatch.setenv("RDY_ACTOR", actor)
    entry = world.config["mcp_servers"].pop("rdy")
    del entry["env"]
    world.config["mcp_servers"][name] = entry
    lines, code = doctor(world, capsys, actor=actor)
    at = next(i for i, line in enumerate(lines) if "on the rdy MCP server" in line)
    assert code == 1 and lines[at + 1] == (
        f"           Run hermes -p garden config set mcp_servers.{name}.env.RDY_ACTOR {value}")
