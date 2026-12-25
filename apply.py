"""hermes rdy setup --apply: make the setup changes after the person says yes.

It refuses without a terminal, lists every change, and makes them only on a
typed yes, each through a Hermes command with an argument list and no shell. It
stops at the first step that fails and says what was and was not done. It never
enables or disables a plugin, never touches Hermes's approval settings and
writes no credential. Before it lists the changes it may ask rdy, as doctor
does, whether a folder is a project.

Hermes imports, all public: hermes_cli.config (load_config, read_raw_config),
hermes_cli.chat_launch (hermes_command) and hermes_constants.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from typing import Any, Callable, NamedTuple, Optional

from . import cli, rulesets

_ENV_NAME = "RDY_ACTOR"
_STORES_KEY = "plugins.entries.rdy.settings.stores"


class Step(NamedTuple):
    text: str  # what changes
    args: list  # the words after "hermes"
    done: Callable[[], bool]  # read back: Hermes does not always fail with a status


class Stop(Exception):
    """A sentence saying why nothing can be done."""


def _raw(*path: str) -> Any:
    """A value of config.yaml exactly as written, so that a rewritten list
    never gets the value of a ${VAR} reference."""
    from hermes_cli.config import read_raw_config

    value: Any = read_raw_config() or {}
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _server_ready(name: str) -> bool:
    entry = _raw("mcp_servers", name)
    return isinstance(entry, dict) and cli.server_on(entry)


def _store_folder(value: Optional[str]) -> Optional[str]:
    """The folder --store names, or None when it is not a folder that exists."""
    if value is None or not value.strip():
        return None
    folder = os.path.abspath(os.path.expanduser(value))
    return folder if os.path.isdir(folder) else None


def _store_entry(value: str, program: str, server: str) -> dict:
    """The stores entry for --store: an rdy project folder or a command."""
    folder = _store_folder(value)
    if folder:
        name = os.path.basename(folder.rstrip(os.sep)) or server
        return {"name": name, "server": server, "command": [program, "--project", folder]}
    try:
        words = shlex.split(value)
    except ValueError:
        words = []
    if not words or cli._which(os.path.expanduser(words[0])) is None:
        raise Stop("--store takes a folder that exists or a command that can be run.")
    words[0] = os.path.expanduser(words[0])
    return {"name": server, "server": server, "command": words}


def _actor_steps(actor: str, steps: list, notes: list) -> None:
    """The .env line and the passthrough name that give the terminal RDY_ACTOR."""
    # What doctor checks: the environment, never the .env file.
    if os.environ.get(_ENV_NAME) == actor:
        notes.append(f"{_ENV_NAME}={actor} is in this profile's environment already.")
    else:
        steps.append(Step(
            f"Set {_ENV_NAME}={actor} in this profile's .env file, in place of any value there.",
            ["config", "set", _ENV_NAME, actor], lambda: True))

    names = _raw("terminal", "env_passthrough")
    if isinstance(names, str):
        names = [part.strip() for part in names.split(",") if part.strip()]
    elif names is None:
        names = []
    if not isinstance(names, list):
        raise Stop("terminal.env_passthrough in config.yaml is not a list. Fix it first.")
    if _ENV_NAME in names:
        notes.append(f"{_ENV_NAME} is in terminal.env_passthrough already.")
    else:
        wanted = [*names, _ENV_NAME]
        steps.append(Step(
            f"Add {_ENV_NAME} to terminal.env_passthrough in config.yaml.",
            ["config", "set", "terminal.env_passthrough", json.dumps(wanted)],
            lambda: _raw("terminal", "env_passthrough") == wanted))


def _with_project(args: list, folder: str) -> list:
    """args with the folder in place of ${workspaceFolder} after --project."""
    new: list = []
    for item in args:
        if item == cli.WORKSPACE and new and new[-1] == "--project":
            item = folder
        elif item == f"--project={cli.WORKSPACE}":
            item = f"--project={folder}"
        new.append(item)
    return new


def _folder_change(program: str, actor: str, timeout: int, config: dict, server: str,
                   args: Any, store_folder: Optional[str]) -> tuple:
    """(which folder, the arguments with its path, None) for the folder rdy
    starts in, or (None, None, a note) when they stay as they are. args: the
    entry's arguments as written, or as this run adds them. A path or a
    terminal.cwd that the person set stays. The path goes in the MCP entry and not in terminal.cwd,
    which would also move the terminal of messaging chats."""
    _, entry = cli.find_server(config, program)
    if cli._fixed_project((entry or {}).get("args")):
        return None, None, (f"The MCP server {server} has a project's path already. "
                            "It stays as it is.")
    by_hand = "\n".join([
        "Set the folder rdy starts in yourself. Do one of these:",
        *cli.folder_choices(cli.hermes_words(cli._profile_name())),
        "Then type /reload mcp in a session.",
    ])
    if not cli._keeps_workspace(args):
        # Neither of the two ways would change where these arguments start rdy.
        return None, None, (
            f"The MCP server {server} has no '{cli.WORKSPACE}' after --project, so its arguments "
            "stay as they are.\nPut --project and the project's own path in its args in "
            "config.yaml yourself. Then type /reload mcp in a session.")

    if cli._terminal_cwd(config):
        return None, None, ("terminal.cwd is set already. It stays as it is, and rdy "
                            "starts in that folder.")
    folder = store_folder or os.getcwd()
    which = "the --store folder" if store_folder else "this folder"
    try:
        answer, reason = cli._ask_project(program, folder, timeout, actor)
    except Exception as exc:
        answer, reason = None, f"it could not be asked ({type(exc).__name__})"
    if answer is None:
        return None, None, f"Not known whether {which} is an rdy project: {reason}.\n{by_hand}"
    if not answer:
        return None, None, f"rdy could not open {which} as a project.\n{by_hand}"
    # Hermes would read ${...} in the path as a reference.
    if "${" in folder or not folder.isprintable():
        return None, None, f"The path of {which} cannot be written into the entry.\n{by_hand}"
    return which, _with_project([str(item) for item in args], folder), None


def _add_step(program: str, actor: str, server: str, args: list,
              which: Optional[str]) -> Step:
    """The hermes mcp add step. which: the folder whose path is in args, if this
    run put it there."""
    text = f"Add the MCP server {server} to mcp_servers"
    if which:
        text += (f", with the path of {which} after --project. rdy is started once to check "
                 "it, and then starts in that folder for every chat of this profile, "
                 "wherever the chat is started.")
    else:
        text += ". rdy is started once to check it."
    env = ["--env", f"{_ENV_NAME}={actor}"] if actor else []
    return Step(
        text,
        ["mcp", "add", server, "--command", program, *env, "--args", *args],
        lambda: _server_ready(server) and (
            not which or _raw("mcp_servers", server, "args") == args))


def plan(program: str, actor: str, store: Optional[str],
         timeout: int = rulesets.DEFAULT_TIMEOUT) -> tuple:
    """(steps, notes)."""
    from hermes_cli.config import load_config

    config = load_config() or {}
    name, entry = cli.find_server(config, program)
    steps, notes = [], []
    server = name or "rdy"
    # An entry that is turned off is not added again: hermes mcp add would write
    # a new one and lose what the person set in it.
    add = entry is None
    if add:
        args = ["mcp", "--project", cli.WORKSPACE]
    else:
        args = _raw("mcp_servers", server, "args")
        notes.append(f"The MCP server {server} is there already and is not added again.")

    which, wanted, note = _folder_change(program, actor, timeout, config, server, args,
                                         _store_folder(store))
    if note:
        notes.append(note)

    if add:
        # With a known folder, one command writes the whole entry: a running
        # gateway never reads it with ${workspaceFolder} still in it.
        steps.append(_add_step(program, actor, server, wanted or args, which))
    elif wanted:
        steps.append(Step(
            f"Put the path of {which} in place of '{cli.WORKSPACE}' in the MCP server "
            f"{server}. rdy then starts in that folder for every chat of this profile, "
            "wherever the chat is started.",
            ["config", "set", f"mcp_servers.{server}.args",
             json.dumps(wanted, ensure_ascii=False)],
            lambda: _raw("mcp_servers", server, "args") == wanted))
    # After the path, so that a running gateway never reads the entry half done.
    if not add and not cli.server_on(entry):
        steps.append(Step(
            f"Turn the MCP server {server} on. Its other settings stay.",
            ["config", "set", f"mcp_servers.{server}.enabled", "true"],
            lambda: _server_ready(server)))

    if actor:
        _actor_steps(actor, steps, notes)
    else:
        notes.append(f"The actor setting is empty, so {_ENV_NAME} is not set.")

    if store is not None:
        new = _store_entry(store, program, server)
        stores = _raw("plugins", "entries", "rdy", "settings", "stores") or []
        if not isinstance(stores, list):
            raise Stop("The stores setting in config.yaml is not a list. Fix it first.")
        kept = [s for s in stores if not (isinstance(s, dict) and s.get("name") == new["name"])]
        verb = "Add" if len(kept) == len(stores) else "Replace"
        wanted_stores = [*kept, new]
        steps.append(Step(
            f"{verb} the store {new['name']} in the plugin's stores setting. The plugin runs "
            f"its command: {shlex.join(new['command'])}",
            ["config", "set", _STORES_KEY, json.dumps(wanted_stores)],
            lambda: _raw("plugins", "entries", "rdy", "settings", "stores") == wanted_stores))
    return steps, notes


def _words() -> str:
    """The start of a hermes command a person can paste for this profile."""
    return cli.hermes_words(cli._profile_name())


def _hermes() -> list:
    """The command that runs this Hermes. The profile in use goes to it as
    HERMES_HOME (_environment); the default one also needs -p, or Hermes would
    take the profile last picked with "hermes profile use"."""
    try:
        from hermes_cli.chat_launch import hermes_command

        command = list(hermes_command())
    except Exception:
        found = shutil.which("hermes")
        if not found:
            raise Stop(f"The hermes program was not found. Use {_words()} rdy setup and add "
                       "the lines yourself.")
        command = [found]
    return [*command, "-p", "default"] if cli._profile_name() == "default" else command


def _environment() -> dict:
    home = cli._hermes_home()
    return dict(os.environ, HERMES_HOME=str(home)) if home else dict(os.environ)


def _call(argv: list) -> int:
    try:
        return subprocess.run(argv, env=_environment()).returncode
    except (OSError, KeyboardInterrupt):
        return 1


def _report(done: list, failed: Step, left: list) -> None:
    print("\nStopped: a step failed.")
    for label, steps in (("Done", done), ("Failed", [failed]), ("Not done", left)):
        print(f"{label}:" if steps else f"{label}: nothing")
        for step in steps:
            print(f"  - {step.text}")
    print(f"The failed step may have changed something. Run {_words()} rdy doctor to see.")


def run(program: str, actor: str, store: Optional[str] = None,
        timeout: int = rulesets.DEFAULT_TIMEOUT) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Run this yourself in a terminal. Nothing was changed.")
        return 1
    if cli._which(program) is None:
        print("rdy program not found. Install rdy from its official install page first. "
              "Nothing was changed.")
        return 1
    try:
        hermes = _hermes()
        steps, notes = plan(program, actor, store, timeout)
    except Stop as stop:
        print(f"{stop} Nothing was changed.")
        return 1

    if not steps:
        for note in notes:
            print(f"{note}\n")
        print("Nothing needs changing by setup.")
        return _check(hermes)

    words = _words()
    print("hermes rdy setup --apply will make these changes:\n")
    for number, step in enumerate(steps, 1):
        print(f"{number}. {step.text}\n   {words} {shlex.join(step.args)}")
    for note in notes:
        print(f"\n{note}")
    print()
    try:
        answer = input("Make these changes? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        print("Nothing was changed.")
        return 1

    for index, step in enumerate(steps):
        print(f"\n{step.text}")
        try:
            good = _call([*hermes, *step.args]) == 0 and step.done()
        except Exception:
            good = False
        if not good:
            _report(steps[:index], step, steps[index + 1:])
            return 1
    print("\nAll changes are made. A running Hermes gateway checks the MCP entries on its "
          "own, about once a minute.\nA chat that you start before the gateway has taken the "
          "change up starts without rdy tools:\nwait about a minute, or type /reload mcp, and then "
          "start a new chat.\n"
          "A server that failed to start before can wait longer for its next try.")
    return _check(hermes)


def _check(hermes: list) -> int:
    print("Now the check:\n")
    return _call([*hermes, "rdy", "doctor"])
