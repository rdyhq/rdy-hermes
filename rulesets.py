"""The rules section of the system prompt, and what it is built from.

Hermes shows its skill list in every system prompt, and this gives rdy's rules
the same standing: numbered steps with the real tool names of each rdy server,
the rulesets this profile always loads, and each store's menu of the person's
and the project's optional rulesets.

The settings and the MCP server list are read each time a section is built, so a
setting made after the plugin loaded counts in the next session. The section is
built once per session and reused, so the system prompt does not change between
turns (prompt caching).

A store's command that is missing, slow, failing or not answering in rdy's JSON
loses only its menu lines, with one warning. Nothing here raises or blocks. A
store's command is run only while the section is built, and by doctor, never in
a tool hook.
Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import selectors
import signal
import subprocess
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Mapping, NamedTuple, Optional

logger = logging.getLogger(__name__)

SECTION_ID = "rdy.rulesets"
MAX_CHARS = 3900
WHEN_CHARS = 120
NAME_CHARS = 80
# The most of a store command's output that is read.
OUTPUT_BYTES = 2 * 1024 * 1024
DEFAULT_TIMEOUT = 5
_STORE_NAME_CHARS = 64
# The ids of the load setting are never left out of the section, so the list is
# bounded: as JSON it stays within this many characters.
LOAD_CHARS = 1500
# rdy's own reply lists its built-in rulesets, so the menu leaves them out.
_MENU_LAYERS = ("person", "project")
# Sessions remembered: a long-running gateway must not grow without end.
REMEMBERED = 512

INTRO = (
    "rdy: this work keeps its rules in rdy. Before your first action on a task, do "
    "these steps, in every new conversation and also when rdy gives no warning."
)
SEVERAL = (
    " Do them for each store whose project the task touches, and do each one's step 1 "
    "before any other work."
)
SUBAGENT = (
    "rdy: you are a subagent. You have not read the rules that your parent read, and "
    "rdy may not warn you, because you share your parent's rdy connection. Call "
    "rdy_instructions yourself, as step 1 says."
)
BOUND = (
    "If rdy_session answers that the connection is already bound to another actor or "
    "run, do not call it again; repeat step 1."
)

# For a session with no rdy tools: the person hears of it. {hermes}: the
# command's start for this profile.
NO_TOOLS = (
    "If this session has no rdy tools, in your tool list or through tool_search, tell the "
    "person so, and name {hermes} rdy doctor and /reload mcp."
)

# rdy refuses a whole load call over one id of another form.
_LOAD_ID = re.compile(
    r"(?:(?:person|project):[A-Za-z]{1,3}-[0-9A-HJKMNP-TV-Z]{5}"
    r"|rdy:(?=.{1,64}\Z)[a-z0-9]+(?:-[a-z0-9]+)*)\Z")
# rdy takes 1 to 256 bytes with no control characters.
_SESSION_ID = re.compile(r'[^\x00-\x1f\x7f-\x9f"]+\Z')


class Store(NamedTuple):
    name: str
    command: Optional[list]  # None: the setting is not a list of words
    server: str  # the MCP server's name as Hermes puts it in tool names, or ""


class Settings(NamedTuple):
    stores: list
    menu: bool
    timeout: int
    actor: str
    load: list
    program: str
    hermes: str = "hermes"  # the start of a hermes command for this profile


def usable_session_id(value: Any) -> str:
    """The session id when rdy can take it, else ""."""
    if not isinstance(value, str) or not _SESSION_ID.match(value):
        return ""
    try:
        return value if len(value.encode("utf-8")) <= 256 else ""
    except UnicodeError:
        return ""


def remember(table: OrderedDict, key: Any, value: Any = True) -> None:
    """Put key in a table that keeps the latest REMEMBERED entries."""
    table[key] = value
    table.move_to_end(key)
    while len(table) > REMEMBERED:
        table.popitem(last=False)


_warned: OrderedDict = OrderedDict()
_warned_lock = threading.Lock()


def warn_once(session: str, store: str, reason: str) -> None:
    with _warned_lock:
        if (session, store, reason) in _warned:
            return
        remember(_warned, (session, store, reason))
    logger.warning("W_HOOK_UNAVAILABLE: rdy %s: %s", store, reason)


# --- MCP tool names and servers -------------------------------------------------


def mcp_name(value: Any) -> str:
    """A server name as Hermes writes it in a tool name."""
    return re.sub(r"[^A-Za-z0-9_]", "_", str(value or ""))


def tool_name(server: str, tool: str) -> str:
    """mcp__<server>__<tool>, shortened the way Hermes shortens a name over 64."""
    full = f"mcp__{server}__{tool}"
    if len(full) <= 64:
        return full
    suffix = "_" + hashlib.sha256(full.encode("utf-8")).hexdigest()[:8]
    return full[:64 - len(suffix)] + suffix


def program_base(program: Any) -> str:
    base = re.split(r"[/\\]", str(program or ""))[-1]
    return re.sub(r"\.(?:exe|cmd|bat|com)$", "", base, flags=re.I).lower()


def turned_off(entry: Mapping) -> bool:
    off = ("false", "no", "off", "0")
    return (str(entry.get("enabled", True)).strip().lower() in off
            or str(entry.get("disabled", False)).strip().lower() in ("true", "yes", "on", "1"))


def rdy_servers(mcp_servers: Any, stores: list, program: str) -> list:
    """The enabled rdy servers, by the name Hermes puts in tool names: named by
    a store, or a command that is rdy with mcp among its arguments."""
    if not isinstance(mcp_servers, Mapping):
        return []
    named = {store.server or mcp_name(store.name) for store in stores}
    programs = {"rdy", program_base(program)}
    found = []
    for name, entry in mcp_servers.items():
        if not isinstance(entry, Mapping) or turned_off(entry):
            continue
        safe = mcp_name(name)
        args = entry.get("args")
        runs_rdy = (isinstance(args, list) and "mcp" in args
                    and program_base(entry.get("command")) in programs)
        if (safe in named or runs_rdy) and safe not in found:
            found.append(safe)
    return found


def configured_servers(settings: Settings) -> list:
    """rdy_servers of Hermes's config. Never raises."""
    try:
        from hermes_cli.config import load_config

        config = load_config() or {}
        return rdy_servers(config.get("mcp_servers"), settings.stores, settings.program)
    except Exception:
        warn_once("", "config", "the list of MCP servers could not be read")
        return []


# --- settings -----------------------------------------------------------------


def parse_stores(value: Any) -> list:
    """The stores setting. An entry with no name is dropped; command is None
    when it is not a list of words."""
    stores = []
    if not isinstance(value, (list, tuple)):
        if value:
            warn_once("", "stores", "the setting is not a list")
        return stores
    for item in value:
        name = _one_line(item.get("name")) if isinstance(item, Mapping) else ""
        if not name:
            warn_once("", "stores", "an entry has no name")
            continue
        command = item.get("command")
        good = (isinstance(command, (list, tuple)) and bool(command)
                and all(isinstance(word, str) for word in command) and bool(command[0]))
        server = item.get("server")
        server = mcp_name(server.strip()) if isinstance(server, str) else ""
        stores.append(Store(name[:_STORE_NAME_CHARS], list(command) if good else None, server))
    return stores


def parse_load(value: Any) -> list:
    """The load setting: ruleset ids, each once. Anything else is left out."""
    if not isinstance(value, (list, tuple)):
        if value:
            warn_once("", "load", "the setting is not a list")
        return []
    ids: list = []
    for item in value:
        if not isinstance(item, str) or not _LOAD_ID.match(item):
            warn_once("", "load", "a value is not a ruleset id")
        elif item not in ids:
            if len(json.dumps(ids + [item])) > LOAD_CHARS:
                warn_once("", "load", "too many ruleset ids; the rest are left out")
                break
            ids.append(item)
    return ids


def parse_menu(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "no", "off", "0")
    return value is not False


def parse_timeout(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return DEFAULT_TIMEOUT


# --- a store's menu -------------------------------------------------------------


def read_menu(command: Optional[list], timeout: int, actor: str) -> tuple:
    """(every ruleset rdy lists, None), or (None, reason). Never raises.

    The reason never holds the command or anything it printed."""
    if command is None:
        return None, "the command is not a list of words"
    try:
        out, reason = _run([*command, "--json", "instructions"], timeout, actor)
        if reason:
            return None, reason
        entries = _optional_entries(json.loads(out.decode("utf-8")))
    except Exception:
        return None, "the answer is not rdy's JSON menu"
    if entries is None:
        return None, "the answer is not rdy's JSON menu"
    return entries, None


def actor_env(actor: str) -> dict:
    """What the actor setting adds to an environment: nothing when it is empty."""
    return {"RDY_ACTOR": actor} if actor else {}


def _run(argv: list, timeout: int, actor: str) -> tuple:
    try:
        # A session of its own, so that a timeout also stops what a wrapper
        # script started: otherwise its children hold the pipe open.
        process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=dict(os.environ, **actor_env(actor)), start_new_session=True)
    except (OSError, ValueError):
        return b"", "the command could not be started"
    try:
        out = _read(process, timeout)
        if out is None:
            _stop(process)
            return b"", "the answer is too long"
    except subprocess.TimeoutExpired:
        _stop(process)
        return b"", f"no answer within {timeout} seconds"
    except BaseException:
        _stop(process)
        raise
    process.stdout.close()
    if process.returncode != 0:
        return b"", f"the command exited with status {process.returncode}"
    return out, None


def _read(process: subprocess.Popen, timeout: int) -> Optional[bytes]:
    """The whole output once the process has ended, or None when it is more
    than OUTPUT_BYTES. Raises TimeoutExpired."""
    deadline = time.monotonic() + timeout
    chunks, size = [], 0
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or not selector.select(left):
                raise subprocess.TimeoutExpired(process.args, timeout)
            chunk = os.read(process.stdout.fileno(), 65536)
            if not chunk:
                break
            size += len(chunk)
            if size > OUTPUT_BYTES:
                return None
            chunks.append(chunk)
    process.wait(timeout=max(deadline - time.monotonic(), 0))
    return b"".join(chunks)


def _stop(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (AttributeError, OSError):
        process.kill()
    try:
        if process.stdout:
            process.stdout.close()
        process.wait(timeout=1)
    except (OSError, subprocess.SubprocessError):
        pass


def _optional_entries(answer: Any) -> Optional[list]:
    menu = answer.get("menu") if isinstance(answer, dict) else None
    if not isinstance(menu, list):
        return None
    entries = []
    for item in menu:
        if not (isinstance(item, dict) and isinstance(item.get("id"), str)
                and isinstance(item.get("required"), bool)):
            return None
        # A row whose id is not rdy's form is left out: it goes into the system prompt.
        if _LOAD_ID.match(item["id"]):
            entries.append(item)
    return entries


def _one_line(value: Any) -> str:
    """One line of plain text. An HTML comment opener is split, because Hermes
    frames plugin sections with comments and drops a section that holds one."""
    if not isinstance(value, str):
        return ""
    text = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    return text.replace("<!--", "<! --")


def _menu_line(entry: dict) -> str:
    when = _one_line(entry.get("when"))[:WHEN_CHARS].rstrip()
    name = _one_line(entry.get("name"))[:NAME_CHARS].rstrip()
    return f"- {_one_line(entry['id'])} ({name}): {when}"


# --- the text -------------------------------------------------------------------


class Block(NamedTuple):
    """One run of numbered steps: for a server, or ("") for any rdy server."""

    header: str
    server: str
    prefixes: list  # server names for the tool search sentence
    stores: list  # indexes into Settings.stores


def block_load(block: Block, load: list, known: dict) -> list:
    """The load ids for one block's steps: all of them, or, when the menu of
    each of its stores was read, those that one of its stores knows.
    known: store index -> the ids its menu lists."""
    if not block.stores or any(index not in known for index in block.stores):
        return load
    return [i for i in load if any(i in known[index] for index in block.stores)]


def _blocks(stores: list, servers: list) -> list:
    if not stores:
        return [Block("On each rdy server whose project the task touches:", "", servers, [])]
    grouped: OrderedDict = OrderedDict()
    for index, store in enumerate(stores):
        known = mcp_name(store.name) if mcp_name(store.name) in servers else ""
        grouped.setdefault(store.server or known, []).append(index)
    blocks = []
    for server, members in grouped.items():
        names = ", ".join(stores[i].name for i in members)
        header = f"{'Store' if len(members) == 1 else 'Stores'} {names}:"
        blocks.append(Block(header, server, [server] if server else servers, members))
    return blocks


def _step_lines(block: Block, settings: Settings, menu: list, load: list) -> list:
    """The numbered steps of one block; menu holds its headings and ruleset lines."""
    def call(tool: str) -> str:
        return tool_name(block.server, tool) if block.server else f"its {tool}"

    instructions = call("rdy_instructions")
    first = (f"Before any other tool call on a task (a tool_search that finds it may come "
             f"first), call {instructions} once with "
             f"{json.dumps({'load': load} if load else {})}. The reply holds "
             f"the required rules{' and these rulesets together' if load else ''}. "
             "It is long and Hermes may save it to a file; read the whole file before you go on. "
             "The rdy:start and rdy:loop skills and hermes rdy doctor may come first.")
    if load:
        first += (" If rdy refuses the call because of one of these ids, call it again with no "
                  "arguments, then load the other ids one at a time.")
    steps = [[first]]
    arguments = json.dumps({"actor": _one_line(settings.actor)[:200] or "<your actor>",
                            "run": "<short name for this task>"},
                           ensure_ascii=False)
    steps.append([f"Only if rdy answers that no session is open (E_NO_SESSION): call "
                  f"{call('rdy_session')} with {arguments}, then repeat step 1. {BOUND}"])
    some = f'{instructions} with {{"load": ["<id>"]}}'
    if menu:
        steps.append([f"Load any of these when its line fits your task, by calling {some}:", *menu])
    elif not load:
        steps.append([f"Load each ruleset that fits your task: {some}."])
    prefixes = " or ".join(f"mcp__{s}__" for s in block.prefixes) or "mcp__<server>__"
    steps.append(["The rdy tools may not be in your tool list yet: find them with tool_search. "
                  f"Their names start with {prefixes}."])
    lines = []
    for number, (first, *rest) in enumerate(steps, 1):
        lines.append(f"{number}. {first}")
        lines.extend(rest)
    return lines


def _render(blocks: list, settings: Settings, child: bool, menus: dict, known: dict) -> str:
    """menus: store index -> its ruleset lines; known: as in block_load."""
    several = len(settings.stores) > 1
    lines = [(SUBAGENT if child else INTRO) + (SEVERAL if several else "")]
    for block in blocks:
        if block.header:
            lines.append(block.header)
        menu: list = []
        for index in block.stores:
            if index in menus:
                menu.append(f"Rulesets in {settings.stores[index].name}:")
                menu.extend(menus[index])
        lines.extend(_step_lines(block, settings, menu,
                                 block_load(block, settings.load, known)))
    if not child:
        lines.append(NO_TOOLS.format(hermes=settings.hermes))
    return "\n".join(lines)


def compose(settings: Settings, servers: list, child: bool, entries: dict,
            known: Optional[dict] = None) -> tuple:
    """(the section's text, its blocks). entries: store index -> its optional
    rulesets; known: as in block_load.

    Menu lines are added only while the text stays within MAX_CHARS. Each
    ruleset is listed once, under the first store that gives its id, and not
    when the load setting names it. When not all fit, the stores take turns.
    The steps and the load ids are never left out."""
    known = known or {}
    blocks = _blocks(settings.stores, servers)
    if len(_render(blocks, settings, child, {}, known)) > MAX_CHARS:
        # Too many stores for steps of their own: one run of steps, and a line
        # for each store's tools.
        members = [i for block in blocks for i in block.stores]
        tools = [f"Store {settings.stores[i].name}: tools start with mcp__{block.server}__."
                 for block in blocks if block.server for i in block.stores]
        one = Block("\n".join(tools), "", servers, members)
        if len(_render([one], settings, child, {}, known)) > MAX_CHARS:
            one = Block("", "", [], members)
        blocks = [one]
    seen = set(settings.load)
    ranked = []
    for index in sorted(entries):
        rank = 0
        for entry in entries[index]:
            if entry["id"] not in seen:
                seen.add(entry["id"])
                ranked.append((rank, index, _menu_line(entry)))
                rank += 1
    kept: dict = {}
    text = _render(blocks, settings, child, kept, known)
    for _, index, line in sorted(ranked):
        trial = {**kept, index: [*kept.get(index, []), line]}
        candidate = _render(blocks, settings, child, trial, known)
        if len(candidate) <= MAX_CHARS:
            kept, text = trial, candidate
    return text, blocks


# --- the section ----------------------------------------------------------------


class Section:
    """The section's content callable: content(info) -> str.

    It also remembers which sessions it was asked for, and which are subagents."""

    def __init__(self, read_settings: Callable[[], Settings],
                 read_servers: Callable[[Settings], list] = configured_servers) -> None:
        self.read_settings, self.read_servers = read_settings, read_servers
        self._built: OrderedDict = OrderedDict()
        self._seen: OrderedDict = OrderedDict()
        self._children: OrderedDict = OrderedDict()
        self._load_facts: OrderedDict = OrderedDict()  # sid -> (ids left out, {server: ids})
        self._lock = threading.Lock()

    def built(self, sid: str) -> bool:
        with self._lock:
            return sid in self._seen

    def is_child(self, sid: str) -> bool:
        with self._lock:
            return sid in self._children

    def load_facts(self, sid: str) -> tuple:
        """(the load ids left out of this session's section, {server: the load
        ids in that server's step})."""
        with self._lock:
            return self._load_facts.get(sid, (frozenset(), {}))

    def carry_load_facts(self, old: str, new: str) -> None:
        with self._lock:
            if old in self._load_facts and new not in self._load_facts:
                remember(self._load_facts, new, self._load_facts[old])

    def __call__(self, info: Any = None) -> str:
        info = info if isinstance(info, Mapping) else {}
        sid = usable_session_id(info.get("session_id"))
        child = info.get("platform") == "subagent"
        with self._lock:
            if sid:
                remember(self._seen, sid)
                if child:
                    remember(self._children, sid)
                if sid in self._built:
                    return self._built[sid]
        try:
            text = self._build(sid, child)
        except Exception as exc:
            warn_once(sid, "section", f"it could not be built ({type(exc).__name__})")
            return ""
        if not sid or not text:
            return text
        with self._lock:
            text = self._built.setdefault(sid, text)
            while len(self._built) > REMEMBERED:
                self._built.popitem(last=False)
        return text

    def _build(self, sid: str, child: bool) -> str:
        settings = self.read_settings()
        servers = self.read_servers(settings)
        if not settings.stores and not servers:
            return ""
        entries, known = {}, {}
        if settings.menu:
            for index, store in enumerate(settings.stores):
                found, reason = read_menu(store.command, settings.timeout, settings.actor)
                if reason:
                    warn_once(sid, store.name, reason)
                else:
                    known[index] = {row["id"] for row in found}
                    entries[index] = [row for row in found
                                      if not row["required"] and row.get("layer") in _MENU_LAYERS]
        gone: list = []
        if settings.stores and len(known) == len(settings.stores):
            listed = set().union(*known.values())
            gone = [i for i in settings.load if i not in listed]
            if gone:
                warn_once("", "load", "rdy does not know these ids, so they are left out: "
                          + ", ".join(gone))
                settings = settings._replace(load=[i for i in settings.load if i in listed])
        text, blocks = compose(settings, servers, child, entries, known)
        if sid:
            steps = {block.server: block_load(block, settings.load, known)
                     for block in blocks if block.server}
            with self._lock:
                remember(self._load_facts, sid, (frozenset(gone), steps))
        return text

    def check_stores(self) -> list:
        """[(name, reason or None)] for doctor. Reads each menu, changes nothing."""
        settings = self.read_settings()
        return [(store.name, read_menu(store.command, settings.timeout, settings.actor)[1])
                for store in settings.stores]

    def store_servers(self) -> list:
        """[(store name, the MCP server it goes with)] for doctor."""
        return [(store.name, store.server or mcp_name(store.name))
                for store in self.read_settings().stores]
