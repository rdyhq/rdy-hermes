"""/rdy in a session and hermes rdy status: what the plugin has seen, and the
cards rdy says are pending.

rdy has no command that says what a session holds, so the ruleset lines say
what the plugin saw. The cards come from each store's command with
--json pending. Nothing here changes anything in rdy.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Optional

from . import rulesets

CARDS_SHOWN = 10


def _cards(store: rulesets.Store, settings: rulesets.Settings) -> Optional[tuple]:
    """([(ref, kind)], how many are pending), or None when rdy gives no readable answer."""
    if store.command is None:
        return None
    try:
        out, reason = rulesets._run(
            [*store.command, "--json", "pending"], settings.timeout, settings.actor)
        if reason:
            return None
        answer = json.loads(out.decode("utf-8"))
        items = [(rulesets._one_line(item["ref"])[:80], rulesets._one_line(item["kind"])[:20])
                 for item in answer["items"]]
        omitted = answer.get("omitted", 0)
        return items, len(items) + (omitted if isinstance(omitted, int) else 0)
    except Exception:
        return None


def _card_lines(store: rulesets.Store, settings: rulesets.Settings) -> list:
    found = _cards(store, settings)
    if found is None:
        return [f"Store {store.name}: rdy did not answer."]
    items, total = found
    if not total:
        return [f"Store {store.name}: no cards are pending."]
    shown = items[:CARDS_SHOWN]
    listed = ", ".join(f"{ref} ({kind})" for ref, kind in shown)
    if total > len(shown):
        listed += f", and {total - len(shown)} more"
    count = "1 card is" if total == 1 else f"{total} cards are"
    return [f"Store {store.name}: {count} pending: {listed}."]


def _server(store: rulesets.Store) -> str:
    return store.server or rulesets.mcp_name(store.name)


def session_reply(read_settings: Callable[[], rulesets.Settings], sessions: Any,
                  session_id: Any) -> str:
    """The reply of /rdy."""
    try:
        settings = read_settings()
        sid = rulesets.usable_session_id(session_id)
        loads, missing = sessions.seen(sid)
        lines = ["rdy status for this session.",
                 f"Session id: {sid}." if sid else "Session id: not known yet."]

        def seen(label: str, server: str) -> None:
            lines.append(f"{label}: rulesets loaded in this session, as seen by the plugin: "
                         f"{', '.join(loads.get(server, [])) or 'none yet'}.")
            lines.append(f"{label}: rdy said these rulesets apply and are not loaded: "
                         f"{', '.join(missing.get(server, [])) or 'none seen'}.")

        for store in settings.stores:
            seen(f"Store {store.name}", _server(store))
            lines.extend(_card_lines(store, settings))
        # A load on a server that no store names is still shown.
        named = {_server(store) for store in settings.stores}
        for server in sorted((set(loads) | set(missing)) - named):
            seen(f"Server {server}", server)
        if not settings.stores:
            lines.append("No cards are shown: the stores setting is not set.")
        return "\n".join(lines)
    except Exception as exc:
        rulesets.warn_once(str(session_id), "status", f"not read ({type(exc).__name__})")
        return "rdy: the status could not be read."


def status_lines(read_settings: Callable[[], rulesets.Settings]) -> tuple:
    """(lines, exit code) of hermes rdy status."""
    settings = read_settings()
    lines = ["rdy status."]
    if not settings.stores:
        lines.append("No cards are shown: the stores setting is not set.")
    for store in settings.stores:
        lines.append(f"Store {store.name}: MCP server {_server(store)}.")
        lines.extend(_card_lines(store, settings))
    return lines, 0
