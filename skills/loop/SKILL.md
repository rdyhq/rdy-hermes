---
name: loop
description: "The day-to-day rdy loop: check the setup, load rdy's rules, read and brief, write, check tensions and suspects, propose. Use for any rdy work after the project exists."
version: 0.1.0
author: rdy
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [rdy, planning, decisions]
    related_skills: ["rdy:start"]
---

# The rdy loop

rdy's MCP tools show to you as `mcp__rdy__rdy_<name>`. This skill is the short
loop. rdy's own instructions say what you may do; call `rdy_instructions`.

## 1. Check the setup, every session

Run `hermes rdy doctor` in the terminal before any rdy work. If a line says
missing, tell the person which one and its fix, then stop.

Unless the plugin's `actor` setting is empty, three of the lines are about
RDY_ACTOR, the name rdy is told for you (`agent:hermes` by default):

- RDY_ACTOR=agent:hermes on the rdy MCP server
- RDY_ACTOR=agent:hermes in this profile's environment (.env)
- RDY_ACTOR in terminal.env_passthrough

When the person set another value, doctor prints `<the actor setting>` in its
place.

## 2. The loop

1. If you have not loaded rdy's rules in this conversation, follow the numbered rdy
   steps in the system prompt. Without them, call `rdy_instructions` once, with
   `load` set to the rulesets your task needs. Only if rdy answers `E_NO_SESSION`,
   call `rdy_session`, then call `rdy_instructions` again.
   Hermes refuses a kungfu value in a tool_call when the tool's parameters do not
   list it. Leave it out then, and go on when a reply warns that a call has no
   kungfu value.
2. Read and brief: `rdy_overview`, `rdy_read`, `rdy_search`, then `rdy_brief` on what
   you will change.
3. Write with `rdy_write` (or `rdy_decide`, `rdy_supersede`, `rdy_revoke`), as
   rdy's instructions say.
4. Check `rdy_tensions` and `rdy_suspects`, and handle what they list as rdy's
   instructions say.
5. Propose with `rdy_propose`, with a plain summary for the person.
6. Tell the person the proposal id and version, and what changed in one or two
   lines. For what comes after, follow rdy's instructions.

Never ask the person to paste a key, token or password.
