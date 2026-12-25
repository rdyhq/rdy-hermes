"""rdy for Hermes Agent: the connection to rdy. rdy's steps and ruleset menu in
the system prompt, session pairing, notes while a session runs, two skills, the
/rdy command and the hermes rdy command.

The agent reaches rdy through rdy's own MCP server, which the person adds with
the line hermes rdy setup prints. This plugin adds no tools of its own.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from . import apply, cli, rulesets, session, status

logger = logging.getLogger(__name__)

_SKILLS = Path(__file__).resolve().parent / "skills"


def register(ctx: Any) -> None:
    # Read once, when the plugin loads.
    program = str(ctx.get_config("rdy_path", "rdy") or "rdy")
    # Passed on as it is: rdy checks the form. Empty: the plugin sets no RDY_ACTOR.
    # A control character would break the printed .env line or stop a process from starting.
    actor = str(ctx.get_config("actor", cli.AGENT_ACTOR) or "").strip()
    if not actor.isprintable():
        rulesets.warn_once("", "actor", "the setting holds a line break or another control "
                                        "character, so agent:hermes is used")
        actor = cli.AGENT_ACTOR

    def read_settings() -> rulesets.Settings:
        """The other settings as they are now: read at each use outside
        pre_tool_call, so one made after the plugin loaded counts without a
        restart."""
        return rulesets.Settings(
            stores=rulesets.parse_stores(ctx.get_config("stores", [])),
            menu=rulesets.parse_menu(ctx.get_config("menu", True)),
            timeout=rulesets.parse_timeout(
                ctx.get_config("timeout_seconds", rulesets.DEFAULT_TIMEOUT)),
            actor=actor,
            load=rulesets.parse_load(ctx.get_config("load", [])),
            program=program,
            hermes=cli.hermes_words(cli._profile_name()),
        )

    section = rulesets.Section(read_settings)
    in_child = getattr(ctx, "in_delegated_child", None)
    sessions = session.Sessions(section, in_child or (lambda: False))

    def pre_tool_call(tool_name: str = "", args: Any = None, **kwargs: Any) -> Any:
        """Never blocks: adds the session id to rdy_session calls."""
        return sessions.pairing(tool_name, args, kwargs.get("session_id"))

    ctx.register_hook("pre_tool_call", pre_tool_call)

    # A failure from here on must not unload the plugin, as register() raising would.
    for name in ("post_tool_call", "transform_tool_result", "post_compaction", "pre_llm_call"):
        try:
            ctx.register_hook(name, getattr(sessions, name))
        except Exception as exc:
            logger.warning("rdy: no %s hook: %s", name, exc)
    try:
        ctx.register_system_prompt_section(rulesets.SECTION_ID, section)
    except Exception as exc:
        logger.warning("rdy: no rules section in the system prompt: %s", exc)

    for folder in sorted(_SKILLS.iterdir()):
        skill = folder / "SKILL.md"
        if folder.is_dir() and skill.is_file():
            ctx.register_skill(folder.name, skill)

    # The agent name for the terminal. Hermes asks for it as each tool process starts.
    register_env = getattr(ctx, "register_session_env", None)
    if register_env is not None and actor:
        try:
            register_env(["RDY_ACTOR"], lambda session_id: {"RDY_ACTOR": actor})
        except Exception as exc:
            logger.warning("rdy: the terminal does not get RDY_ACTOR from the plugin: %s", exc)

    def rdy_command(raw_args: str = "", session_id: str = "", **_: Any) -> str:
        return status.session_reply(read_settings, sessions, session_id)

    try:
        ctx.register_command("rdy", rdy_command,
                             description="rdy status for this session: rulesets and waiting cards")
    except Exception as exc:
        logger.warning("rdy: no /rdy command: %s", exc)

    ctx.register_cli_command(
        name="rdy",
        help="check, set up and show rdy for Hermes",
        description="hermes rdy doctor checks the setup; hermes rdy setup prints the lines to add, "
                    "and with --apply makes the changes after you say yes; hermes rdy status "
                    "shows what rdy says is pending.",
        setup_fn=cli.setup_parser,
        handler_fn=cli.make_handler(
            lambda: program,
            actor=actor, check_stores=section.check_stores,
            store_servers=section.store_servers,
            status=lambda: status.status_lines(read_settings),
            apply=lambda store: apply.run(program, actor, store, read_settings().timeout),
            timeout=lambda: read_settings().timeout),
    )
