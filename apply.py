"""hermes rdy setup --apply: make the setup changes after the person says yes.

It refuses without a terminal, lists every change, and makes them only on a
typed yes, each through a Hermes command with an argument list and no shell. It
stops at the first step that fails and says what was and was not done. It never
enables or disables a plugin, never touches Hermes's approval settings and
writes no credential.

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

from . import cli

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
    return isinstance(entry, dict) and str(entry.get("enabled", True)).lower() != "false"


def _store_entry(value: str, program: str, server: str) -> dict:
    """The stores entry for --store: an rdy project folder or a command."""
    folder = os.path.abspath(os.path.expanduser(value))
    if value.strip() and os.path.isdir(folder):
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


def plan(program: str, actor: str, store: Optional[str]) -> tuple:
    """(steps, notes)."""
    from hermes_cli.config import load_config

    config = load_config() or {}
    name, entry = cli.find_server(config, program)
    steps, notes = [], []
    server = name or "rdy"
    if entry is None or str(entry.get("enabled", True)).lower() == "false":
        text = f"Add the MCP server {server} to mcp_servers. rdy is started once to check it."
        if entry is not None:
            text = (f"Add the MCP server {server} again, because it is turned off. "
                    "Hermes asks before it replaces the entry.")
        env = ["--env", f"{_ENV_NAME}={actor}"] if actor else []
        steps.append(Step(
            text,
            ["mcp", "add", server, "--command", program, *env,
             "--args", "mcp", "--project", cli.WORKSPACE],
            lambda: _server_ready(server)))
    else:
        notes.append(f"The MCP server {server} is there already and stays as it is.")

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
            raise Stop("The hermes program was not found. Use hermes rdy setup and add the "
                       "lines yourself.")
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
    print("The failed step may have changed something. Run hermes rdy doctor to see.")


def run(program: str, actor: str, store: Optional[str] = None) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Run this yourself in a terminal. Nothing was changed.")
        return 1
    if cli._which(program) is None:
        print("rdy program not found. Install rdy from its official install page first. "
              "Nothing was changed.")
        return 1
    try:
        hermes = _hermes()
        steps, notes = plan(program, actor, store)
    except Stop as stop:
        print(f"{stop} Nothing was changed.")
        return 1

    print("hermes rdy setup --apply will make these changes:\n")
    for number, step in enumerate(steps, 1):
        print(f"{number}. {step.text}\n   hermes {shlex.join(step.args)}")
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
    print("\nAll changes are made. Now the check:\n")
    return _call([*hermes, "rdy", "doctor"])
