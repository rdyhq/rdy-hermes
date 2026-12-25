# rdy for Hermes Agent

Plan with rdy from Hermes.

rdy keeps what a team intends and decided, and gives it to people as a docs site
and to agents as briefings and rules. This plugin is the connection between
Hermes and rdy. It has no rules of its own about what the agent may do in rdy:
rdy's own instructions say that, and the agent reads them with
`rdy_instructions`.

## Changed from 0.2.0

0.2.0 blocked an agent's approvals, relays and some other acts in Hermes. 0.3.0
blocks nothing: every call reaches rdy, and rdy decides. It decides from the actor
it is told and from the project's authority policy.

- The actor: in the agent's terminal, the plugin tells rdy who is calling through
  `RDY_ACTOR`. rdy takes a terminal command without it as yours. Over MCP, the
  agent gives its name in `rdy_session`.
- The policy: it says what an agent may land without a person, and which people may
  approve.
- Relays: an agent can pass your answer on to rdy with your words as evidence, and
  rdy records it as relayed. 0.2.0 blocked this. The policy has no setting that
  turns it off.

If you relied on the block, read rdy's `rdy:approvals` ruleset before you update.

## What you get

- **rdy's rules in every session.** With an rdy MCP server or the `stores`
  setting, each new session's system prompt holds the steps to load rdy's rules,
  and with `stores` the ruleset menu of each store. After a compaction, a resume
  or a branch, a short note says what to do again.
- **Two skills.** `rdy:start` sets up a first project. `rdy:loop` is the
  day-to-day loop: read, write, check tensions, propose.
- **`hermes rdy doctor`, `setup` and `status`.** Doctor checks the setup and
  changes nothing. Setup prints the three things to add and writes nothing;
  `setup --apply` makes the changes after you say yes. Status shows what rdy says
  is pending.
- **Session pairing.** The plugin puts the Hermes session id on `rdy_session`
  calls.
- **`/rdy` in a session.** It shows the session id, the rulesets the plugin saw
  and the cards rdy says are pending.
- **The agent's name in the terminal.** Where Hermes allows it, the plugin gives
  the agent's terminal processes `RDY_ACTOR`.

The agent uses rdy's own MCP server, so it always gets rdy's current tools. The
plugin adds no tools of its own.

## Requirements

- Hermes Agent 0.23.6 or newer.
- rdy 0.54.0 or newer, installed separately from rdy's official install page. The
  plugin never installs or downloads rdy.
- Linux or macOS.
- The `hermes rdy` commands need Hermes's default `plugins.isolation:
  in_process`. With `host` they are not available.

## Install

1. Install the plugin:

   ```
   hermes plugins install rdyhq/rdy-hermes
   ```

   Once it is in the Hermes plugin catalog, `hermes plugins install rdy` works
   too.

2. Turn it on. Plugins stay off until you enable them:

   ```
   hermes plugins enable rdy
   ```

3. Check that it loaded: `hermes plugins list` shows rdy as enabled, with its
   version.

## Connect Hermes to rdy

Run `hermes rdy setup`. It prints three things to add. You can add them
yourself, or let [setup make the changes](#let-setup-make-the-changes). For a
named profile, put `-p <profile>` after `hermes` in every `hermes` command of the
setup.

1. **The rdy MCP server.** In a folder that is already an rdy project (no
   project yet? run `rdy init` there first), run this line exactly as printed:

   ```
   hermes mcp add rdy --command rdy --env RDY_ACTOR=agent:hermes --args mcp --project '${workspaceFolder}'
   ```

   Hermes starts rdy once to check the line, and rdy needs a project for that.
   If that check fails, Hermes may still save the entry, but turned off. Doctor
   tells you; run `hermes rdy setup --apply` inside an rdy project to turn it on.
   Keep the single quotes: without them the shell empties `${workspaceFolder}`
   before Hermes sees it. `--env` must come before `--args`, because `--args`
   takes the rest of the line. Hermes may offer a tool picker. Keep every tool.

   **Set the folder rdy starts in.** Hermes runs your chats in a gateway, also a
   chat you start in a terminal, and it starts a gateway when none is running. The
   gateway starts rdy once for the profile, not once for each chat.
   `${workspaceFolder}` is then the `terminal.cwd` setting or, when that is not
   set, the gateway's folder, usually your home folder. The folder you start a
   chat in does not count. If the folder is not an rdy project, the agent gets no
   rdy tools. One rdy entry serves one project. For a second project, add a second
   entry under another name, use another profile, or change the folder. Do one of
   these:

   - set `terminal.cwd` to the project's folder with
     `hermes config set terminal.cwd /path/to/project`. Chats from messaging
     platforms then also start their terminal there;
   - or put the project's own path in place of `${workspaceFolder}` in the rdy
     entry under `mcp_servers` in your profile's `config.yaml`.

   Then type `/reload mcp` in a session. Hermes asks before it reloads.

2. **One line in your profile's `.env`:**

   ```
   RDY_ACTOR=agent:hermes
   ```

3. **RDY_ACTOR in `terminal.env_passthrough`** in your profile's `config.yaml`:

   ```yaml
   terminal:
     env_passthrough:
       - RDY_ACTOR
   ```

Then type `/reload mcp` in a session (a new session does not connect rdy by
itself; a running Hermes picks up the change within minutes), and run
`hermes rdy doctor`:

```
rdy for Hermes: doctor

  ok       rdy 0.54.0 found (needs 0.54.0 or newer)
  ok       rdy MCP server entry
  ok       RDY_ACTOR=agent:hermes on the rdy MCP server
  ok       --project's folder in the server's arguments is an rdy project
  ok       RDY_ACTOR=agent:hermes in this profile's environment (.env)
  ok       RDY_ACTOR in terminal.env_passthrough
  ok       rdy plugin enabled
  note     stores setting not set: no ruleset menus in the system prompt

All set. The agent can use rdy.
```

This is the output after a complete setup, with the project's own path in the MCP
entry, as `setup --apply` writes it.

Doctor reads the setup; it does not ask the running Hermes whether rdy is
connected.

- With the project's own path in the MCP entry, doctor checks that folder. One
  row for it takes the place of the `${workspaceFolder}` row and the folder row.
- With `${workspaceFolder}` kept and `terminal.cwd` set to an absolute path,
  doctor checks that folder. If rdy cannot open it as a project, the row says
  `missing`.
- With neither set, doctor always warns that `terminal.cwd` is not set, because
  the gateway starts rdy in its own folder, usually your home folder. A row also
  says whether the folder doctor runs in is an rdy project. That folder does not
  decide where rdy starts.

When rdy does not answer within `timeout_seconds`, the folder's row is a `warn`.
Doctor says "All set" only when nothing is missing, no folder or `terminal.cwd`
row warns and the `actor` setting is not empty. Otherwise its last lines say what is
not right or not known.

**Why steps 2 and 3 matter.** The MCP entry's `env` reaches only the MCP
server. Steps 2 and 3 give the agent's terminal and code runs the same agent
name. rdy takes a terminal command without `RDY_ACTOR` as yours.

### Let setup make the changes

```
hermes rdy setup --apply
hermes rdy setup --apply --store /path/to/project
```

Run it in a terminal, inside an rdy project. It changes your Hermes config, so it
refuses without a terminal. It lists every change and asks
`Make these changes? [y/N]`. When nothing needs changing, it says so, asks
nothing and runs doctor. Only after you type yes does it:

1. add rdy's MCP server with `hermes mcp add`, when there is none (Hermes may
   offer a tool picker). The same command puts the project's path after
   `--project`, so rdy starts in that folder for every chat of the profile,
   wherever the chat is started. The project is the `--store` folder, else the
   folder you run it in;
2. in an rdy entry that is there already, turned on or off, with
   `${workspaceFolder}`, put that path in its place with `hermes config set`,
   with the same effect. Then it turns an entry that is off on with
   `hermes config set`. The entry's other settings stay;
3. set `RDY_ACTOR` in the profile's `.env` with `hermes config set`, replacing
   any value there. When the profile's environment has that value already, it
   says so and leaves the file as it is;
4. add `RDY_ACTOR` to `terminal.env_passthrough`;
5. with `--store`, add that store to the `stores` setting, or replace the store
   of the same name. `--store` takes an rdy project folder or a command.

It writes the path only when rdy opens that folder as a project and neither
`terminal.cwd` nor a path in the entry is set. It never overwrites one that you
set. When rdy refuses the folder or does not answer, setup writes no path: an
entry it adds keeps `${workspaceFolder}`, and it prints the two ways to set the
folder, for you to do.

Then it runs doctor. If a step fails, it stops and says what was done and what
was not. It does not enable or disable the plugin, change any Hermes approval
setting or write a password, key or token. It does not install rdy or run `rdy init`.

A running Hermes gateway checks the MCP entries in your config on its own, about
once a minute. A chat that you start before the gateway has taken the change up
starts without rdy tools: wait about a minute, or type `/reload mcp`, and then
start a new chat. A server that failed to start before can wait longer for its
next try.

## First run

1. Open Hermes in your project folder and ask it to start with rdy.
2. The agent loads `rdy:start` and runs `hermes rdy doctor`. The skill and doctor
   may come before rdy's rules are loaded.
3. It checks that the profile's rdy starts in this folder. It asks before
   `rdy init` makes an rdy project, then asks you to type `/reload mcp`.
4. It asks before `rdy setup`, which makes your own empty rules project if you
   have none, and adds a three-line note at the top of `CLAUDE.md` and `AGENTS.md`
   that tells agents to call `rdy_session` and `rdy_instructions`.
5. It loads rdy's rules, as the steps in the system prompt say.
6. It drafts a first plan from your topic and proposes it.

You end with an rdy project and a first proposal.

## Day to day

The agent loads `rdy:loop`. It checks the setup, loads rdy's rules if it has not
in this conversation, reads and briefs, writes, checks tensions and suspects, and
proposes. What the agent may do in rdy, at this step and every other, is in
rdy's own instructions.

## rdy's rules in the system prompt

Hermes shows its skill list in every system prompt. A section of the plugin's
own gives rdy's rules the same standing. It appears when Hermes has an rdy MCP
server that is turned on, or when the `stores` setting names a store. A server
counts when a store names it, or when its command is rdy (or your `rdy_path`
program) with `mcp` among its arguments.

The section holds numbered steps with the real tool names of each server:

1. Before any other tool call on a task (a `tool_search` that finds the tool may
   come first), call `rdy_instructions` once, with your `load` setting's ids as
   `load`, or with no arguments when there are none. One reply holds the required
   rules and those rulesets. It is long and Hermes may save it to a file, which
   the agent reads in full. The `rdy:start` and `rdy:loop` skills and
   `hermes rdy doctor` may come first.
2. Only if rdy answers that no session is open (`E_NO_SESSION`): call
   `rdy_session` with the `actor` setting and a short name for the task, then
   repeat step 1. The plugin adds the Hermes session id to the call, except
   in a subagent. If
   `rdy_session` says the connection is already bound to another actor or run, do
   not call it again; repeat step 1.
3. Load any ruleset whose "when" line fits the task. With `stores`, the menu
   lists your own and the project's optional rulesets: id, name and "when" line
   (cut to 120 characters). rdy's built-in rulesets are not listed, because rdy's
   own reply lists them. With a `load` setting and no menu, this step is left out.
4. The rdy tools may have to be found first with Hermes's `tool_search`.

Without `stores`, the steps are general ones for each rdy server. A subagent is
told that it has not read its parent's rules and to load them itself with step 1.
Any other agent is also told to tell you when its session has no rdy tools, and
to name `hermes rdy doctor` and `/reload mcp`.

The section is at most 3,900 characters. When the menus do not fit, menu lines
are left out, and the stores take turns. The steps and the `load` ids stay. It is
built once per session, so the system prompt does not change between turns.

Settings, in `config.yaml`:

```yaml
plugins:
  entries:
    rdy:
      settings:
        stores:
          - name: docs
            server: rdy       # this store's MCP server; without it, name is used
            command: ["rdy", "--project", "/path/to/project"]
        load: ["person:d-AB12C"]  # rulesets this profile always loads
        menu: true              # false: keep the steps, leave the menus out
        timeout_seconds: 5      # for each store's command and doctor's question
```

`stores`, `load`, `menu` and `timeout_seconds` are read when a session's section
is built, so a change counts in the next new session, without a restart.
`rdy_path` and `actor` are read when the plugin loads. Restart Hermes after a
change to be sure it counts; `hermes rdy` commands use the new value at once.

The plugin adds `--json instructions` to each store's command and reads the menu
from the answer. It runs the command when it builds the section, and in
`hermes rdy doctor`. If a command is missing, too slow, fails or answers with
something else, that store's menu lines are left out and Hermes logs
`W_HOOK_UNAVAILABLE: rdy <store>: <reason>`. The steps still show. The commands
run one after another, each with the timeout, so several stores that do not
answer delay a session's first prompt by the timeout each.

## While a session runs

- **The session id.** The plugin puts the Hermes session id on every
  `rdy_session` call as `harness_session`, except in a subagent.
- **After a resume or a branch,** the next turn asks the agent to call
  `rdy_instructions` again, and to call `rdy_session` only if rdy answers that no
  session is open. So the new session id reaches rdy only in that case.
- **After a compaction,** the next tool result or turn says to call
  `rdy_instructions` again if the rules' text is gone, and names the rulesets the
  plugin saw loaded and your `load` setting, to send in that one call. A call to
  `rdy_instructions` clears the note.
- **kungfu.** rdy's tools do not list a `kungfu` parameter, and Hermes refuses an
  unlisted one in a `tool_call`. A note after rdy's warning says that the warning
  is expected then.

All sessions and subagents of one Hermes profile can share one rdy connection.
Then rdy may count a ruleset as loaded for a session that never read it, and may
refuse a second `rdy_session`. A session is
paired when its own `rdy_session` call succeeds. On a shared
connection rdy refuses that call when it names another actor or run than the
first one, and a session that never makes the call is not paired.

## Status

`/rdy` in a session shows the session id and, for each store, the rulesets that
were loaded, the rulesets rdy warned are not loaded, and at most ten cards that
rdy says are pending. `hermes rdy status` shows each store's MCP server and
cards. Neither changes anything in rdy.

The ruleset lines show only what the plugin saw, because rdy has no command that
says what a session holds. The card lines run each store's command with
`--json pending`. In a shared chat, every member can read the reply to `/rdy`.

## What it does not do

What 0.3.0 does not do:

- No note before an edit or a command.
- No blocking of any call.
- No loading of rulesets on the agent's behalf.
- After a compaction rdy still counts the rulesets as loaded; the note only asks
  the agent to load them again.
- No installing of rdy, no `rdy init` by setup and no enabling of the plugin.
- No tools of its own.

## Honest limits

- The plugin runs the store commands written in its settings, on your machine.
  Check the `stores` setting if something else, an agent included, can edit your
  `config.yaml`.

## What it runs on your machine

- The local rdy program: `hermes rdy doctor` runs `rdy --version`, and
  `rdy --project <folder> --json pending` to ask whether a folder is an rdy
  project: the path in the MCP entry, else `terminal.cwd`'s folder, else the
  folder you run it in. `hermes rdy setup --apply` asks the same about the
  `--store` folder, else the folder you run it in, before it lists the changes.
  rdy may start its daemon for that folder, as other rdy commands do.
- Each store's command with `--json pending` added, when you use `/rdy` or
  `hermes rdy status`.
- With `hermes rdy setup --apply`, after your yes: `hermes mcp add`,
  `hermes config set` and `hermes rdy doctor`. With nothing to change, it asks
  nothing and runs `hermes rdy doctor`.
- Each command in the `stores` setting, with `--json instructions` added and
  `RDY_ACTOR` set to the `actor` setting (when it is not empty), when a session's
  system prompt is built and in `hermes rdy doctor`. With no `stores`, nothing
  more runs.
- Five hooks. The one before a tool call adds the session id to `rdy_session`
  calls. The others see tool results and add the notes above. The plugin reads
  its settings and the MCP server list from your Hermes config.
- One session environment entry, `RDY_ACTOR`, for the terminal processes Hermes
  starts, unless the `actor` setting is empty.
- Kept in memory only, for the latest sessions: the built sections, the ids of
  loaded rulesets, the ids rdy warned about and which notes are still due.
- The plugin makes no network calls of its own (a store command you set may), and
  has no stored credentials, no saved state of its own, no telemetry and no background
  process of its own. The rdy MCP server is started by Hermes from
  your own config.
- Doctor reads your Hermes config and the environment Hermes loaded. It never
  opens your `.env` file and never prints a setting's value.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `rdy_path` | `rdy` | The rdy program. |
| `stores` | empty | Stores whose menus go in the system prompt, each `{name, server, command: [...]}`. |
| `load` | empty | Ruleset ids this profile always loads, such as `person:d-AB12C`. An id is `person:` or `project:` with rdy's id, or `rdy:` with a name; other values are left out. So are ids that rdy does not list, when every store's menu was read. |
| `menu` | `true` | `false` keeps the steps and leaves the menus out. |
| `timeout_seconds` | `5` | How long to wait for each store's command, and for doctor's question about the project folder. |
| `actor` | `agent:hermes` | The value the plugin puts in `RDY_ACTOR` for the agent's terminal and the store commands, so rdy knows who is calling. rdy checks its form. A value with a line break or another character that cannot be printed is replaced by the default, and Hermes logs a warning. Empty: the plugin sets nothing, and rdy takes a terminal command without RDY_ACTOR as yours. |

`rdy_path` and `actor` are read when the plugin loads. Restart Hermes after a
change to be sure it counts; `hermes rdy` commands use the new value at once. The
others count in the next new session.

If you change `actor`, use the same value in the `.env` line and the MCP entry.
`hermes rdy setup` and `doctor` follow the setting.

Set them in the Hermes desktop app's plugin settings, or in `config.yaml`:

```yaml
plugins:
  entries:
    rdy:
      settings:
        rdy_path: /opt/rdy/bin/rdy
```

If you set it, use the same path in the `hermes mcp add` line.

## Remove it

```
hermes plugins disable rdy
hermes plugins remove rdy
hermes mcp remove rdy
```

Then delete the `RDY_ACTOR` lines from your profile's `.env` and
`terminal.env_passthrough`.

## License

MIT. See [LICENSE](LICENSE).
