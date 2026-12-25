---
name: start
description: "Start using rdy in this project: check the setup, make an rdy project if there is none, add rdy's note for agents, and draft a first plan. Use when the person asks to start with rdy."
version: 0.1.0
author: rdy
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [rdy, planning, decisions]
    related_skills: ["rdy:loop"]
---

# Start with rdy

rdy keeps what a team intends and decided. You read and write it through rdy's
MCP tools (shown to you as `mcp__rdy__rdy_<name>`). rdy's own instructions say
what you may do; call `rdy_instructions`.

## Steps

1. Check the setup. Run `hermes rdy doctor` in the terminal.
   - If it says the rdy program is not found, stop. Tell the person to install rdy
     from its official install page. Do nothing else.
   - If any other line says missing, show the person that line and its fix, then
     stop. One exception: if the only missing line says that terminal.cwd's folder
     is not one rdy can open, and that is this project folder, go on to step 2.
2. Check the project and the folder rdy starts in. Hermes starts rdy in one folder
   for the whole profile. Run `hermes config get mcp_servers.rdy.args` and
   `hermes config get terminal.cwd`. If your rdy tools are named
   `mcp__<server>__rdy_<name>` with another server name, use that name in place of
   rdy. If the system prompt names `hermes -p <profile>`, use that in place of
   hermes.
   The folder is the path after --project. If `${workspaceFolder}` stands there, it
   is terminal.cwd. A terminal.cwd that is not a full path, such as `.`, counts as
   not set.
   - If the folder is not this project folder, is not set, or you cannot tell, tell
     the person that the rdy tools do not open this project. Show them the two ways
     to set the folder that `hermes rdy setup` prints, then stop.
   - Run `rdy status` in the terminal, in the project folder. If there is no rdy
     project, ask: "Make an rdy project in this folder (rdy init)?" Run `rdy init`
     only after a yes. Then ask the person to type `/reload mcp`, so the rdy server
     opens the new project.
3. Add rdy's note for agents. Ask: "rdy setup makes your own empty rules project if
   you have none, and adds a three-line note at the top of CLAUDE.md and AGENTS.md
   that tells agents to call rdy_session and rdy_instructions. Run it?"
   Run `rdy setup` only after a yes.
   - If doctor warned about `.hermes.md`, Hermes loads that file instead of AGENTS.md.
     Ask before adding the same three lines at the top of `.hermes.md` too.
4. Follow the numbered rdy steps in the system prompt to load the rules.
   Hermes refuses a kungfu value in a tool_call when the tool's parameters do not
   list it. Leave it out then, and go on when a reply warns that a call has no
   kungfu value.
5. Ask the person what the plan is about. Draft a first plan from their own topic,
   then follow `rdy:loop` from its step 2 to a proposal.

Never ask the person to paste a key, token or password.
