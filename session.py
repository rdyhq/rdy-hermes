"""What the plugin does while a session runs: it names the Hermes session on
rdy_session, notes a warning that is expected in Hermes, remembers the loaded
rulesets, and says to load them again after a compaction or a resume.

Nothing here blocks a call. Every method catches its own errors,
logs one warning and adds nothing. State is kept in memory only.
"""

from __future__ import annotations

import json
import re
import threading
from collections import OrderedDict
from typing import Any, Callable, Optional

from . import rulesets

KUNGFU_WARNING = "no kungfu value"
KUNGFU_NOTE = (
    "rdy plugin note: if this tool's parameters do not list kungfu, this warning is "
    "expected and you can go on. Do not load the rules again because of it, unless you no "
    "longer have their text."
)
COMPACTED = (
    "rdy: this conversation was just shortened, so the rules you loaded from rdy may be "
    "gone. If you no longer have their full text, call rdy_instructions again before your "
    "next action, once on each rdy server you use"
)
RESUMED = (
    "rdy: this Hermes session was resumed or branched. Before your next tool call, repeat "
    "step 1 of the rdy rules: call rdy_instructions on each rdy server you use. Only if rdy "
    "answers that no session is open (E_NO_SESSION), call rdy_session with your actor and "
    "run, then repeat step 1; the plugin adds the new session id. " + rulesets.BOUND
)
# rdy's warning that a ruleset covers an action and is not loaded, read with
# the escaping of nested JSON taken away.
COVERAGE_WARNING = "has not been loaded"
_COVERAGE_FIX = re.compile(
    r'load: \["((?:person|project|rdy):[A-Za-z0-9._-]+)"\]\} and read it')
# A longer result may be saved to a file, of which the model sees only the
# start, so a note goes in front of it.
_APPEND_UP_TO = 8000


def _base(tool_name: Any) -> str:
    return str(tool_name or "").strip().lower().rsplit("__", 1)[-1]


def _server_of(tool_name: Any) -> str:
    """The <server> of mcp__<server>__<tool>, or ""."""
    name = str(tool_name or "").strip()
    if not name.startswith("mcp__"):
        return ""
    server, _, _ = name[len("mcp__"):].rpartition("__")
    return server


def wrapper_calls(args: Any) -> "tuple[list, bool]":
    """([(name, arguments)], complete) of a tool_call wrapper's arguments, read
    as Hermes reads them: {calls: [{name, arguments}]} or {name, arguments},
    with JSON text where an object belongs. complete is False when any part
    could not be read."""
    if not isinstance(args, dict):
        return [], False
    raw = args.get("calls")
    if raw is None:
        raw = [{"name": args.get("name"), "arguments": args.get("arguments")}]
    raw, complete = _from_json(raw)
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) or not raw:
        return [], False
    calls = []
    for item in raw:
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip():
            complete = False
            continue
        arguments = item.get("arguments")
        if arguments is None or (isinstance(arguments, str) and not arguments.strip()):
            arguments = {}
        arguments, readable = _from_json(arguments)
        if not readable or not isinstance(arguments, dict):
            complete = False
        calls.append((name.strip(), arguments))
    return calls, complete


def _from_json(value: Any) -> "tuple[Any, bool]":
    if not isinstance(value, str):
        return value, True
    try:
        return json.loads(value, strict=False), True
    except (ValueError, RecursionError):
        return value, False


def _with_note(result: str, note: str) -> str:
    if len(result) <= _APPEND_UP_TO:
        return f"{result}\n\n{note}"
    return f"{note}\n\n{result}"


class Sessions:
    def __init__(self, section: rulesets.Section, in_child: Callable[[], bool]) -> None:
        self.section, self._in_child = section, in_child
        self._loads: OrderedDict = OrderedDict()  # sid -> {server: [ids]}
        self._missing: OrderedDict = OrderedDict()  # sid -> {server: [ids rdy warned about]}
        self._compacted: OrderedDict = OrderedDict()  # sid -> True until delivered
        self._reminded: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def _child(self, sid: str) -> bool:
        return bool(self._in_child()) or self.section.is_child(sid)

    def _servers(self) -> list:
        return self.section.read_servers(self.section.read_settings())

    # --- pairing ---------------------------------------------------------------

    def pairing(self, tool_name: Any, args: Any, session_id: Any) -> Optional[dict]:
        """pre_tool_call: the modify directive that puts this session's id on
        rdy_session, or None. It does no input or output."""
        try:
            sid = rulesets.usable_session_id(session_id)
            name = str(tool_name or "").strip().lower()
            if not sid or (name != "tool_call" and _base(name) != "rdy_session"):
                return None
            if name != "tool_call":
                if self._child(sid):
                    return None
                return {"action": "modify", "args": {"harness_session": sid}}
            calls, complete = wrapper_calls(args)
            if not complete or not any(_base(n) == "rdy_session" for n, _ in calls) or self._child(sid):
                return None
            paired = [(n, {**a, "harness_session": sid} if _base(n) == "rdy_session" else a)
                      for n, a in calls]
            if args.get("calls") is None:
                return {"action": "modify", "args": {"arguments": paired[0][1]}}
            return {"action": "modify",
                    "args": {"calls": [{"name": n, "arguments": a} for n, a in paired]}}
        except Exception as exc:
            rulesets.warn_once(str(session_id), "session", f"pairing failed ({type(exc).__name__})")
            return None

    # --- loaded rulesets ---------------------------------------------------------

    def post_tool_call(self, tool_name: str = "", args: Any = None, session_id: str = "",
                       status: str = "", result: Any = None, **_: Any) -> None:
        try:
            self._record_warnings(session_id, tool_name, result)
            if status in ("error", "blocked"):
                return
            calls = [(tool_name, args)]
            if str(tool_name).strip().lower() == "tool_call":
                calls = wrapper_calls(args)[0]
            for name, arguments in calls:
                if _base(name) != "rdy_instructions" or not isinstance(arguments, dict):
                    continue
                server, ids = _server_of(name), arguments.get("load")
                if not server or not isinstance(ids, list) or not ids:
                    continue
                self._record(self._loads, session_id, server, rulesets.parse_load(ids))
        except Exception as exc:
            rulesets.warn_once(str(session_id), "session",
                               f"a load was not recorded ({type(exc).__name__})")

    def _record_warnings(self, sid: str, tool_name: Any, result: Any) -> None:
        server = _server_of(tool_name)
        if (not server or not _base(tool_name).startswith("rdy_")
                or not isinstance(result, str) or COVERAGE_WARNING not in result):
            return
        ids = _COVERAGE_FIX.findall(result.replace("\\", ""))
        self._record(self._missing, sid, server, list(dict.fromkeys(ids)))

    def _record(self, table: OrderedDict, sid: str, server: str, ids: list) -> None:
        if not sid or not ids:
            return
        with self._lock:
            servers = table.get(sid, {})
            known = servers.get(server, [])
            servers[server] = (known + [i for i in ids if i not in known])[-64:]
            rulesets.remember(table, sid, servers)

    def seen(self, sid: str) -> tuple:
        """({server: loaded ids}, {server: ids rdy warned about and not loaded since})."""
        with self._lock:
            loads = {s: list(i) for s, i in self._loads.get(sid, {}).items()}
            missing = {s: [i for i in ids if i not in loads.get(s, [])]
                       for s, ids in self._missing.get(sid, {}).items()}
        return loads, {s: i for s, i in missing.items() if i}

    # --- compaction ----------------------------------------------------------------

    def post_compaction(self, session_id: str = "", old_session_id: str = "", **_: Any) -> None:
        try:
            if not session_id:
                return
            if old_session_id and old_session_id != session_id:
                self.section.carry_load_facts(old_session_id, session_id)
            with self._lock:
                if old_session_id and old_session_id != session_id:
                    self._compacted.pop(old_session_id, None)
                    for table in (self._loads, self._missing):
                        entry = table.pop(old_session_id, None)
                        if entry is not None:
                            rulesets.remember(table, session_id, entry)
                rulesets.remember(self._compacted, session_id)
        except Exception as exc:
            rulesets.warn_once(str(session_id), "session",
                               f"a compaction was not noted ({type(exc).__name__})")

    def _take_compaction(self, sid: str) -> bool:
        with self._lock:
            return self._compacted.pop(sid, None) is not None

    def compaction_note(self, sid: str) -> str:
        with self._lock:
            servers = {s: list(i) for s, i in self._loads.get(sid, {}).items()}
        gone, steps = self.section.load_facts(sid)
        always = [i for i in self.section.read_settings().load if i not in gone]
        # When the servers' steps differ, each id goes with the servers that know it.
        differ = len({tuple(ids) for ids in steps.values()}) > 1
        if differ:
            for server, ids in steps.items():
                loaded = servers.get(server, [])
                wanted = loaded + [i for i in ids if i in always and i not in loaded]
                if wanted:
                    servers[server] = wanted
        if differ or len(servers) > 1:
            groups = [f"{', '.join(ids)} (on mcp__{server}__)" for server, ids in servers.items()]
            seen = {i for ids in servers.values() for i in ids}
            rest = [i for i in always if i not in seen]
            if rest:
                groups.append(", ".join(rest))
            listed = "; ".join(groups)
        else:
            ids = [i for loaded in servers.values() for i in loaded]
            listed = ", ".join(ids + [i for i in always if i not in ids])
        if not listed:
            return f"{COMPACTED}."
        return f"{COMPACTED}, with these rulesets in its load argument: {listed}."

    # --- notes ---------------------------------------------------------------------

    def transform_tool_result(self, tool_name: str = "", result: Any = None, session_id: str = "",
                              tool_call_id: str = "", status: str = "", **_: Any) -> Optional[str]:
        """The result with a note added, or None to leave it as it is."""
        try:
            # A call a script makes (execute_code) has no id of its own, and a
            # connector batch entry ("...#1") is parsed: both stay untouched.
            if not isinstance(result, str) or not tool_call_id or "#" in tool_call_id:
                return None
            notes = []
            base = _base(tool_name)
            if (KUNGFU_WARNING in result and base.startswith("rdy_")
                    and _server_of(tool_name) in self._servers()):
                notes.append(KUNGFU_NOTE)
            if session_id and self._take_compaction(session_id):
                if base != "rdy_instructions" or status == "error":
                    notes.append(self.compaction_note(session_id))
            return _with_note(result, "\n".join(notes)) if notes else None
        except Exception as exc:
            rulesets.warn_once(str(session_id), "session", f"no note added ({type(exc).__name__})")
            return None

    def pre_llm_call(self, session_id: str = "", is_first_turn: bool = True,
                     platform: str = "", **_: Any) -> Optional[dict]:
        """Context for this turn: after a resume or a branch, and after a
        compaction that no tool result has carried."""
        try:
            sid = rulesets.usable_session_id(session_id)
            if not sid:
                return None
            notes = []
            servers = self._servers()
            if (not is_first_turn and platform != "subagent" and servers
                    and not self.section.built(sid)):
                with self._lock:
                    if sid not in self._reminded:
                        rulesets.remember(self._reminded, sid)
                        notes.append(RESUMED)
            if self._take_compaction(sid):
                notes.append(self.compaction_note(sid))
            return {"context": "\n".join(notes)} if notes else None
        except Exception as exc:
            rulesets.warn_once(str(session_id), "session", f"no note added ({type(exc).__name__})")
            return None
