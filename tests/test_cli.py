"""hermes rdy doctor and setup, fed made-up facts. No Hermes needed."""

import shutil
import subprocess
from pathlib import Path

import pytest

import cli

GOOD_CONFIG = {
    "mcp_servers": {
        "rdy": {
            "command": "rdy",
            "args": ["mcp", "--project", "${workspaceFolder}"],
            "env": {"RDY_ACTOR": "agent:hermes"},
        }
    },
    "terminal": {"env_passthrough": ["RDY_ACTOR"]},
    "plugins": {"enabled": ["rdy"]},
}


def facts(**changes):
    base = {
        "program_found": True,
        "rdy_version": (0, 54, 0),
        "program": "rdy",
        "config": GOOD_CONFIG,
        "env_actor_ok": True,
        "hermes_md": False,
        "project": {"at": "terminal_cwd", "answer": True, "reason": None},
    }
    base.update(changes)
    return base


def test_doctor_all_ok():
    lines, code = cli.doctor_lines(facts())
    assert code == 0
    assert not any(line.strip().startswith("missing") for line in lines)
    assert sum(1 for line in lines if line.strip().startswith("ok")) == 8
    assert lines[-1].startswith("All set.")


def test_doctor_stops_when_rdy_is_missing():
    lines, code = cli.doctor_lines(facts(program_found=False, rdy_version=None))
    assert code == 1
    text = "\n".join(lines)
    assert "rdy program not found" in text and "official install page" in text
    assert "MCP server" not in text


def test_doctor_names_an_old_rdy():
    lines, code = cli.doctor_lines(facts(rdy_version=(0, 53, 9)))
    assert code == 1
    assert any("rdy 0.53.9 found" in line for line in lines)
    assert any("0.54.0 or newer" in line for line in lines)


def test_doctor_without_server_entry():
    config = dict(GOOD_CONFIG, mcp_servers={})
    lines, code = cli.doctor_lines(facts(config=config))
    assert code == 1
    text = "\n".join(lines)
    assert "missing  rdy MCP server entry" in text
    assert "missing  RDY_ACTOR=agent:hermes on the rdy MCP server" in text


def test_doctor_server_turned_off():
    server = dict(GOOD_CONFIG["mcp_servers"]["rdy"], enabled=False)
    config = dict(GOOD_CONFIG, mcp_servers={"rdy": server})
    lines, code = cli.doctor_lines(facts(config=config))
    assert code == 1 and any("turned off" in line for line in lines)


def test_doctor_server_with_expanded_workspace():
    server = dict(GOOD_CONFIG["mcp_servers"]["rdy"], args=["mcp", "--project", ""])
    config = dict(GOOD_CONFIG, mcp_servers={"rdy": server})
    lines, code = cli.doctor_lines(facts(config=config))
    assert code == 1
    assert any(line.strip().startswith("missing") and "workspaceFolder" in line for line in lines)


def test_doctor_server_with_other_actor():
    server = dict(GOOD_CONFIG["mcp_servers"]["rdy"], env={"RDY_ACTOR": "human:x"})
    config = dict(GOOD_CONFIG, mcp_servers={"rdy": server})
    lines, code = cli.doctor_lines(facts(config=config))
    assert code == 1
    assert "human:x" not in "\n".join(lines)  # never prints a value


def test_doctor_finds_a_server_under_another_name():
    config = dict(GOOD_CONFIG, mcp_servers={"plans": GOOD_CONFIG["mcp_servers"]["rdy"]})
    _, code = cli.doctor_lines(facts(config=config))
    assert code == 0


def test_doctor_env_and_passthrough_missing():
    config = dict(GOOD_CONFIG, terminal={})
    lines, code = cli.doctor_lines(facts(config=config, env_actor_ok=False))
    text = "\n".join(lines)
    assert code == 1
    assert "missing  RDY_ACTOR=agent:hermes in this profile's environment (.env)" in text
    assert "missing  RDY_ACTOR in terminal.env_passthrough" in text
    assert lines[-1] == ("Until both RDY_ACTOR lines are in place, rdy may take commands from "
                         "the agent's terminal as yours.")


def test_doctor_passthrough_as_text():
    config = dict(GOOD_CONFIG, terminal={"env_passthrough": "LANG, RDY_ACTOR"})
    _, code = cli.doctor_lines(facts(config=config))
    assert code == 0


def test_doctor_plugin_not_enabled():
    config = dict(GOOD_CONFIG, plugins={"enabled": ["rdy"], "disabled": ["rdy"]})
    lines, code = cli.doctor_lines(facts(config=config))
    assert code == 1 and any("hermes plugins enable rdy" in line for line in lines)


def test_doctor_warns_about_hermes_md():
    lines, code = cli.doctor_lines(facts(hermes_md=True))
    assert code == 0
    assert any(line.strip().startswith("warn") and ".hermes.md" in line for line in lines)


def test_hermes_md_search(tmp_path):
    project = tmp_path / "garden"
    (project / ".git").mkdir(parents=True)
    (project / "beds").mkdir()
    assert cli._hermes_md_hides_agents(project / "beds") is False
    (project / ".hermes.md").write_text("garden rules\n")
    assert cli._hermes_md_hides_agents(project / "beds") is True


EXPECTED_LINE = ("hermes mcp add rdy --command rdy --env RDY_ACTOR=agent:hermes "
                 "--args mcp --project '${workspaceFolder}'")


def test_setup_prints_the_exact_line():
    lines, code = cli.setup_lines("rdy", None, Path("/tmp/garden-home"))
    assert code == 0
    assert f"   {EXPECTED_LINE}" in lines
    assert "   RDY_ACTOR=agent:hermes" in lines
    assert "       - RDY_ACTOR" in lines
    line = next(l for l in lines if "mcp add" in l)
    assert line.index("--env") < line.index("--args")


def test_setup_prints_the_folder_step():
    lines, _ = cli.setup_lines("rdy", "garden", None)
    text = " ".join(" ".join(lines).split())
    assert "Set the folder rdy starts in." in text
    assert "hermes -p garden config set terminal.cwd /path/to/project" in text
    assert "Chats from messaging platforms then also start their terminal there" in text
    assert "put the project's own path in place of '${workspaceFolder}'" in text
    assert ("a new session does not connect rdy by itself; a running Hermes picks up the "
            "change within minutes") in text
    assert ("One rdy entry serves one project. For a second project, add a second entry under "
            "another name, use another profile, or change the folder. Do one of these:") in text
    assert "older Hermes" not in text


@pytest.mark.parametrize("profile, hermes", [("garden", "hermes -p garden"), (None, "hermes")])
def test_setup_says_to_check_the_same_profile(profile, hermes):
    lines, _ = cli.setup_lines("rdy", profile, None)
    assert lines[1].endswith(f"then check with {hermes} rdy doctor.")


@pytest.mark.parametrize("off", [
    {"enabled": False}, {"enabled": "false"}, {"enabled": " Off "}, {"enabled": "no"},
    {"enabled": 0}, {"disabled": True}, {"disabled": "true"}])
def test_doctor_knows_every_way_a_server_is_turned_off(off):
    server = dict(GOOD_CONFIG["mcp_servers"]["rdy"], **off)
    lines, code = cli.doctor_lines(facts(config=dict(GOOD_CONFIG, mcp_servers={"rdy": server})))
    assert code == 1 and any("turned off" in line for line in lines)


@pytest.mark.parametrize("on", [
    {}, {"enabled": True}, {"enabled": "true"}, {"enabled": 1}, {"disabled": False},
    {"disabled": "false"}])
def test_doctor_takes_a_server_that_is_on(on):
    server = dict(GOOD_CONFIG["mcp_servers"]["rdy"], **on)
    _, code = cli.doctor_lines(facts(config=dict(GOOD_CONFIG, mcp_servers={"rdy": server})))
    assert code == 0


def test_setup_names_a_profile_and_a_custom_program():
    lines, _ = cli.setup_lines("/opt/tools/my rdy", "garden", None)
    line = next(l for l in lines if "mcp add" in l)
    assert line.strip().startswith("hermes -p garden mcp add rdy --command '/opt/tools/my rdy' ")
    assert lines[-4].endswith("hermes -p garden rdy doctor")


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_printed_line_keeps_the_placeholder_in_a_shell():
    lines, _ = cli.setup_lines("rdy", None, None)
    line = next(l for l in lines if "mcp add" in l).strip()
    script = "hermes() { printf '%s\\n' \"$@\"; }\n" + line + "\n"
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout
    args = out.splitlines()
    assert args[-3:] == ["mcp", "--project", "${workspaceFolder}"]
    assert args.index("--env") < args.index("--args")
    assert args[args.index("--env") + 1] == "RDY_ACTOR=agent:hermes"


def test_handler_without_subcommand_exits_2(capsys):
    handler = cli.make_handler(lambda: "rdy")
    with pytest.raises(SystemExit) as stop:
        handler(type("Args", (), {"rdy_command": None})())
    assert stop.value.code == 2
    assert "hermes rdy doctor" in capsys.readouterr().out


def test_an_empty_actor_setting_leaves_rdy_actor_out():
    config = dict(GOOD_CONFIG, terminal={}, mcp_servers={"rdy": {
        "command": "rdy", "args": ["mcp", "--project", "${workspaceFolder}"]}})
    lines, code = cli.doctor_lines(facts(config=config, actor="", env_actor_ok=False))
    assert code == 0
    assert not any("RDY_ACTOR=" in line or "env_passthrough" in line for line in lines)
    lines, _ = cli.setup_lines("rdy", None, None, "")
    text = "\n".join(lines)
    assert "RDY_ACTOR" not in text and "--env" not in text


def test_the_printed_line_quotes_an_actor_of_any_form():
    lines, _ = cli.setup_lines("rdy", None, None, "agent:a b")
    assert any("--env 'RDY_ACTOR=agent:a b' " in line for line in lines)


NO_ACTOR = ("the actor setting is empty: the plugin sets no RDY_ACTOR, and rdy takes a "
            "terminal command without it as yours")


@pytest.mark.parametrize("config", [GOOD_CONFIG, dict(GOOD_CONFIG, mcp_servers={})])
def test_doctor_does_not_say_all_set_with_an_empty_actor(config):
    lines, code = cli.doctor_lines(facts(config=config, actor=""))
    assert f"  warn     {NO_ACTOR}" in lines
    assert not any(line.startswith("All set") for line in lines)
    assert "the actor setting is empty" in lines[-1].lower()
    assert "without RDY_ACTOR as yours." in lines[-1]
    assert code == (0 if config is GOOD_CONFIG else 1)


def test_setup_says_what_rdy_takes_a_command_without_the_name_for():
    lines, _ = cli.setup_lines("rdy", None, None)
    assert lines[-1] == "agent name as the MCP server. rdy takes a command without that name as yours."
