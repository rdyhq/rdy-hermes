"""hermes rdy doctor, setup and status.

doctor checks the setup and changes nothing. It prints ok or missing for each
line and never prints a setting's value, except the names of the stores and of
MCP servers, so the agent may run it too. It runs each store's command once.
setup prints the lines a person adds by hand. It writes nothing. setup --apply
(apply.py) makes the changes after the person says yes. status (status.py) shows
what is pending.

Hermes imports, both on the public list that plugins validate checks:
hermes_cli.config (load_config) and hermes_constants (get_hermes_home,
profile_name_for_home). Catalog rule 11: a plugin never reads a .env file, so
doctor checks RDY_ACTOR in the environment Hermes loaded from the profile's .env.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Optional

if __package__:
    from . import rulesets
else:  # imported by its file name, as the tests do
    import rulesets

RDY_FLOOR = (0, 54, 0)
AGENT_ACTOR = "agent:hermes"
WORKSPACE = "${workspaceFolder}"
_ENV_NAME = "RDY_ACTOR"


def setup_parser(parser: Any) -> None:
    subs = parser.add_subparsers(dest="rdy_command", metavar="{doctor,setup,status}")
    subs.add_parser("doctor", help="check the rdy setup (changes nothing, prints no values)")
    # No abbreviations: --apply changes the config, so it is typed in full.
    setup = subs.add_parser(
        "setup", allow_abbrev=False,
        help="print the lines that connect Hermes to rdy; with --apply, make the changes")
    setup.add_argument("--apply", action="store_true",
                       help="list the changes and make them after you type yes, in a terminal")
    setup.add_argument("--store", metavar="<folder or command>",
                       help="with --apply: also add this store to the plugin's stores setting")
    subs.add_parser("status", help="show what rdy says is pending (changes nothing)")


def make_handler(program: Callable[[], str], actor: str = AGENT_ACTOR,
                 check_stores: Callable[[], list] = list,
                 store_servers: Callable[[], list] = list,
                 status: Optional[Callable[[], tuple]] = None,
                 apply: Optional[Callable[[Optional[str]], int]] = None) -> Callable:
    def handler(args: Any = None, **_: Any) -> int:
        command = getattr(args, "rdy_command", None)
        if command == "doctor":
            facts = gather_facts(program(), actor)
            facts["stores"] = check_stores()
            facts["store_servers"] = store_servers()
            code = print_lines(doctor_lines(facts))
        elif command == "setup" and apply and getattr(args, "apply", False):
            code = apply(getattr(args, "store", None))
        elif command == "setup" and getattr(args, "store", None) is None:
            code = print_lines(setup_lines(program(), _profile_name(), _hermes_home(), actor))
        elif command == "setup":
            print("--store works only with --apply. Nothing was changed.")
            code = 2
        elif command == "status" and status:
            code = print_lines(status())
        else:
            print("Usage: hermes rdy doctor | hermes rdy setup | hermes rdy status")
            code = 2
        if code:
            sys.exit(code)
        return code

    return handler


def print_lines(result: tuple) -> int:
    lines, code = result
    print("\n".join(lines))
    return code


# --- doctor -------------------------------------------------------------------


def gather_facts(program: str, actor: str = AGENT_ACTOR) -> dict:
    """Everything doctor looks at, read once. No file is written."""
    from hermes_cli.config import load_config

    config = load_config() or {}
    return {
        "program_found": _which(program) is not None,
        "rdy_version": _rdy_version(program),
        "program": program,
        "config": config,
        "actor": actor,
        "env_actor_ok": os.environ.get(_ENV_NAME) == actor,
        "hermes_md": _hermes_md_hides_agents(Path.cwd()),
    }


def doctor_lines(facts: dict) -> tuple:
    """(lines, exit code). Pure: tests feed it made-up facts."""
    lines = ["rdy for Hermes: doctor", ""]
    missing = 0
    actor = facts.get("actor", AGENT_ACTOR)
    # A value the person chose is not printed.
    shown = actor if actor == AGENT_ACTOR else "<the actor setting>"

    def row(ok: bool, text: str, fix: str = "") -> None:
        nonlocal missing
        lines.append(f"  {'ok' if ok else 'missing':<8} {text}")
        if not ok:
            missing += 1
            if fix:
                lines.append(f"  {'':<8} {fix}")

    if not facts.get("program_found"):
        row(False, "rdy program not found",
            "Install rdy from its official install page, then run hermes rdy doctor again.")
        lines += ["", "Stopped: nothing else can be checked without rdy."]
        return lines, 1

    floor = ".".join(str(n) for n in RDY_FLOOR)
    version = facts.get("rdy_version")
    if version is None:
        row(False, "rdy version unknown", f"This plugin needs rdy {floor} or newer.")
    elif version < RDY_FLOOR:
        found = ".".join(str(n) for n in version)
        row(False, f"rdy {found} found", f"This plugin needs rdy {floor} or newer. Update rdy.")
    else:
        row(True, f"rdy {'.'.join(str(n) for n in version)} found (needs {floor} or newer)")

    config = facts.get("config") or {}
    name, entry = find_server(config, facts.get("program") or "rdy")
    setup_fix = "Run hermes rdy setup and add the line it prints."
    if entry is None:
        row(False, "rdy MCP server entry", setup_fix)
    elif entry.get("enabled") is False:
        row(False, "rdy MCP server entry is turned off (enabled: false)",
            "Hermes turns it off when its first check fails. Run the hermes rdy setup "
            "line again inside an rdy project.")
    else:
        row(True, "rdy MCP server entry")

    env = (entry or {}).get("env") or {}
    if actor:
        row(isinstance(env, dict) and env.get(_ENV_NAME) == actor,
            f"RDY_ACTOR={shown} on the rdy MCP server", setup_fix)

    row(entry is not None and _keeps_workspace(entry.get("args")),
        f"--project '{WORKSPACE}' kept in the server's arguments", setup_fix)

    env_ok = passthrough_ok = True
    if actor:
        env_ok = bool(facts.get("env_actor_ok"))
        row(env_ok, f"RDY_ACTOR={shown} in this profile's environment (.env)",
            "Add the .env line that hermes rdy setup prints, then start a new session.")

        passthrough_ok = _ENV_NAME in _passthrough(config)
        row(passthrough_ok, "RDY_ACTOR in terminal.env_passthrough",
            "Add RDY_ACTOR to terminal.env_passthrough in config.yaml (hermes rdy setup shows how).")
    else:
        lines.append(f"  {'warn':<8} the actor setting is empty: the plugin sets no RDY_ACTOR, "
                     "and rdy takes a terminal command without it as yours")

    row(plugin_enabled(config), "rdy plugin enabled",
        "Run hermes plugins enable rdy, then start a new session.")

    if facts.get("hermes_md"):
        lines.append(f"  {'warn':<8} .hermes.md here hides AGENTS.md, so rdy's note there does not load")
        lines.append(f"  {'':<8} The rdy:start skill asks before adding rdy's note to .hermes.md too.")

    lines += _store_lines(facts.get("stores"))
    lines += _server_lines(config, facts.get("store_servers") or [],
                           facts.get("program") or "rdy")

    lines.append("")
    unnamed = "rdy takes a terminal command without RDY_ACTOR as yours."
    if missing == 0:
        lines.append("All set. The agent can use rdy." if actor else
                     f"Nothing is missing, but the actor setting is empty: {unnamed}")
        return lines, 0
    lines.append(f"{missing} to fix.")
    if not (env_ok and passthrough_ok):
        lines.append("Until both RDY_ACTOR lines are in place, rdy may take commands from the "
                     "agent's terminal as yours.")
    if not actor:
        lines.append(f"The actor setting is empty: {unnamed}")
    return lines, 1


def _store_lines(stores: Optional[list]) -> list:
    """Rows for the stores setting. A store that does not answer is a warning:
    it costs only its menu lines, so it does not count as missing."""
    if stores is None:
        return []
    if not stores:
        return [f"  {'note':<8} stores setting not set: no ruleset menus in the system prompt"]
    lines = []
    for name, reason in stores:
        if reason is None:
            lines.append(f"  {'ok':<8} store {name}: its command answers")
        else:
            lines.append(f"  {'warn':<8} store {name}: {reason}")
            lines.append(f"  {'':<8} Run that store's command followed by --json instructions to see why.")
    return lines


def _server_lines(config: dict, store_servers: list, program: str) -> list:
    """Warnings about the MCP server each store goes with, and about a too long
    name of any rdy server. A server is named in tool names with every character
    outside A-Za-z0-9_ turned into _."""
    servers = config.get("mcp_servers")
    by_name = {re.sub(r"[^A-Za-z0-9_]", "_", str(name)): entry
               for name, entry in (servers.items() if isinstance(servers, dict) else ())
               if isinstance(entry, dict)}
    lines = []
    for store, server in store_servers:
        entry = by_name.get(server)
        if entry is None:
            lines.append(f"  {'warn':<8} store {store}: its MCP server is not in mcp_servers")
            lines.append(f"  {'':<8} Set server on this store to the name of its rdy MCP server.")
        elif str(entry.get("enabled", True)).strip().lower() in ("false", "no", "off", "0"):
            lines.append(f"  {'warn':<8} store {store}: its MCP server is turned off (enabled: false)")
            lines.append(f"  {'':<8} Turn it on, then start a new session.")
    for server in rulesets.rdy_servers(servers, rulesets.parse_stores(
            [{"name": s, "server": n} for s, n in store_servers]), program):
        if len(f"mcp__{server}__rdy_publication_baseline") > 64:
            lines.append(f"  {'warn':<8} MCP server {server}: its name is too long")
            lines.append(f"  {'':<8} Hermes shortens tool names over 64 characters, and the "
                         "plugin then may not add the session id or its notes. Give the server a "
                         "shorter name.")
    return lines


def find_server(config: dict, program: str = "rdy") -> tuple:
    """The rdy entry under mcp_servers: the one named rdy, else one that runs rdy mcp."""
    servers = config.get("mcp_servers")
    if not isinstance(servers, dict):
        return None, None
    entry = servers.get("rdy")
    if isinstance(entry, dict):
        return "rdy", entry
    wanted = {"rdy", _base(program)}
    for name, item in servers.items():
        if not isinstance(item, dict):
            continue
        args = item.get("args") or []
        if _base(str(item.get("command") or "")) in wanted and isinstance(args, list) and "mcp" in args:
            return name, item
    return None, None


def plugin_enabled(config: dict) -> bool:
    plugins = config.get("plugins")
    if not isinstance(plugins, dict):
        return False
    enabled = plugins.get("enabled") or []
    disabled = plugins.get("disabled") or []
    return isinstance(enabled, list) and "rdy" in enabled and not (
        isinstance(disabled, list) and "rdy" in disabled)


def _keeps_workspace(args: Any) -> bool:
    if not isinstance(args, list):
        return False
    items = [str(a) for a in args]
    for i, item in enumerate(items):
        if item == "--project" and i + 1 < len(items) and items[i + 1] == WORKSPACE:
            return True
        if item == f"--project={WORKSPACE}":
            return True
    return False


def _passthrough(config: dict) -> list:
    terminal = config.get("terminal")
    if not isinstance(terminal, dict):
        return []
    value = terminal.get("env_passthrough")
    if isinstance(value, str):
        return [part.strip() for part in value.split(",")]
    return [str(v) for v in value] if isinstance(value, list) else []


def _base(program: str) -> str:
    base = re.split(r"[/\\]", program or "")[-1]
    return re.sub(r"\.(?:exe|cmd|bat|com)$", "", base, flags=re.I).lower()


def _which(program: str) -> Optional[str]:
    if not program:
        return None
    if os.sep in program or "/" in program:
        return program if os.access(program, os.X_OK) else None
    return shutil.which(program)


def _rdy_version(program: str) -> Optional[tuple]:
    path = _which(program)
    if path is None:
        return None
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"\b(\d+)\.(\d+)\.(\d+)\b", out.stdout or "")
    return tuple(int(n) for n in match.groups()) if match else None


def _hermes_md_hides_agents(start: Path) -> bool:
    """A .hermes.md in this folder or above it, up to the repo root."""
    folder = start
    for _ in range(64):
        if (folder / ".hermes.md").is_file():
            return True
        if (folder / ".git").exists() or folder.parent == folder:
            return False
        folder = folder.parent
    return False


# --- setup --------------------------------------------------------------------


def setup_lines(program: str, profile: Optional[str], home: Optional[Path],
                actor: str = AGENT_ACTOR) -> tuple:
    """(lines, 0). Pure: tests feed it made-up values."""
    hermes = "hermes" if not profile or profile == "default" else f"hermes -p {shlex.quote(profile)}"
    command = shlex.quote(program or "rdy")
    env_file = f" ({home / '.env'})" if home else ""
    config_file = f" ({home / 'config.yaml'})" if home else ""
    env = f" --env {shlex.quote(f'{_ENV_NAME}={actor}')}" if actor else ""
    do = "Do these three steps" if actor else "Do this step"
    lines = [
        "rdy for Hermes: setup",
        f"This writes nothing. {do} yourself, then check with hermes rdy doctor.",
        f"Or run {hermes} rdy setup --apply: it lists the changes and makes them after you say yes.",
        "",
        "1. Add rdy's MCP server. In a folder that is already an rdy project",
        "   (no project yet? run rdy init there first), run this line exactly as it is:",
        "",
        f"   {hermes} mcp add rdy --command {command}{env} --args mcp --project '{WORKSPACE}'",
        "",
        "   Hermes starts rdy once to check the line, and rdy needs a project for that.",
        "   It may offer a tool picker. Keep every tool.",
        "",
    ]
    if actor:
        lines += [
            f"2. Add this line to this profile's .env file{env_file}:",
            "",
            f"   RDY_ACTOR={shlex.quote(actor)}",
            "",
            f"3. Add RDY_ACTOR to terminal.env_passthrough in this profile's config.yaml{config_file}:",
            "",
            "   terminal:",
            "     env_passthrough:",
            "       - RDY_ACTOR",
            "",
            "   Keep any names already in that list.",
            "",
        ]
    lines.append(f"Then type /reload-mcp in a session, or start a new one, and run: {hermes} rdy doctor")
    if actor:
        lines += [
            "",
            "Why steps 2 and 3: they give the agent's terminal and code runs the same",
            "agent name as the MCP server. rdy takes a command without that name as yours.",
        ]
    return lines, 0


def _hermes_home() -> Optional[Path]:
    try:
        from hermes_constants import get_hermes_home
        return Path(get_hermes_home())
    except Exception:
        return None


def _profile_name() -> Optional[str]:
    try:
        from hermes_constants import get_hermes_home, profile_name_for_home
        return profile_name_for_home(get_hermes_home())
    except Exception:
        return None
