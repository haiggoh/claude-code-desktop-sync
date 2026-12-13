---
name: desktop-sync
description: >-
  Manage and troubleshoot MCP-server sync between Claude Code and Claude Desktop.
  Use when the user wants to sync now, check what is/isn't syncing between the two apps,
  add or mirror an MCP server, diagnose why a server or the GitHub connector isn't showing
  up in Claude Desktop, or understand what can and can't be shared between Code and Desktop.
allowed-tools: Bash, Read
---

# Manage Claude Code ⇄ Claude Desktop sync

This skill manages the `claude-code-desktop-sync` plugin, which mirrors **stdio MCP servers**
between Claude Code (`~/.claude.json`) and Claude Desktop's config file, both directions, via a
`SessionStart` hook. Use it to run a sync on demand, report status, and guide the user through the
steps that can't be automated.

## Where things live
- v2 CLI (plugin install): `${CLAUDE_SKILL_DIR}/../../bin/desktop-sync` — a floor-safe sh door
  (lib/door kit) that finds a usable python3 or prints ONE reason naming the root-free route;
  run it with `sh`, never with a `python3` prefix (`${CLAUDE_SKILL_DIR}` IS substituted inside
  skill bodies; `${CLAUDE_PLUGIN_ROOT}` is NOT — only use the latter in hooks.)
- Legacy engine (kept for the standalone `install.py` route and the SessionStart hook):
  `${CLAUDE_SKILL_DIR}/../../bin/sync_code_desktop.py` (plugin) or `~/.claude/desktop-sync/sync_code_desktop.py`
- Sync state (per-server snapshot, PER TARGET): `~/.claude/desktop-sync/last-sync-state.json` (standard
  Desktop build), `last-sync-state-3p.json` (3P build); v2: `last-sync-state-v2.json`
- Active profile (2.1.0): `~/.claude/desktop-sync/active-profile` (default `full`)
- Backups (timestamped, target-labelled in multi-target runs, mode 600): `~/.claude/desktop-sync/backups/`
- Full reference: the plugin's `docs/SYNC-REFERENCE.md` and `docs/PACKAGE-MAP.md`.

## Common actions

**Sync now:** run the v2 CLI's mcp command through the door and relay its report. Exactly ONE
route — resolve it, never fall back to a second engine (a swallowed stderr plus a fallback can
hide partial failure):
```
sh "${CLAUDE_SKILL_DIR}/../../bin/desktop-sync" mcp
```
(stderr is never suppressed; a non-zero exit means the sync did not complete — say so.)
It is silent when nothing changed. Any output tells you what synced and any manual steps. If the
door prints a "needs Python" reason instead, relay it — on a machine without the Command Line
Tools the door names the root-free install route and never breaks the session.

**Profiles (2.1.0, on-demand Desktop MCPs):** run the engine's subcommands through the door
(`--engine` routes to the sibling engine with the same floor check) —
```
sh "${CLAUDE_SKILL_DIR}/../../bin/desktop-sync" --engine profile <name>
```
`profile` (show active), `profile <name>` (switch + sync; affects Desktop configs only, never the
Code config), `profile <name> --dry-run` (preview, zero writes). Servers tagged
`"x-cds-profile": "<name>"` in `~/.claude.json` sync only while that profile is active.
**Per-project:** `--engine project move <server> <dir>` moves a server into `<dir>/.mcp.json`;
`--engine project show <dir>` lists a project's servers. Engine path:
`${CLAUDE_SKILL_DIR}/../../bin/sync_code_desktop.py`
(plugin) or `~/.claude/desktop-sync/sync_code_desktop.py` (standalone).

**Menu / status / plan:** `sh "${CLAUDE_SKILL_DIR}/../../bin/desktop-sync" status` (read-only),
`menu-spec` (pure JSON), or bare `menu` on a TTY for the numbered menu.

**Show status / what is syncing:** read `~/.claude/desktop-sync/last-sync-state.json` and summarize:
the `stdio` servers (auto-synced both ways), `remote` servers (need the manual Desktop connector),
and `skills` (not auto-synced).

**"I added a server in Code but Desktop doesn't have it":** MCP changes take effect at the *next*
session, or run a sync now (above). Then have the user restart Claude Desktop so it reloads its config.

## What this can and cannot do — state this plainly, never over-promise
- ✅ **stdio MCP servers** (command/args/env) sync automatically, both directions. Relative launchers
  like `npx` are rewritten to absolute paths for Desktop (which has no shell `PATH`).
- ⚠️ **HTTP / hosted / header-auth MCP servers** (e.g. a PAT-authenticated `github` connector) can't
  live in the Desktop config file. Tell the user to add it manually:
  **Claude Desktop → Settings → Connectors → Add custom connector**.
- ❌ **Skills** don't auto-sync (Desktop manages skills in-app) — the user adds them in Desktop's UI.
- ❌ **Memory, settings, extensions, and sessions/conversations** are not syncable — separate stores /
  schemas / app-only concepts. Never claim they are shared; give the manual equivalent if asked.

Claude Desktop is a separate app that doesn't read Claude Code's files or run its instructions; the
only Desktop→Code bridge is the hook picking up Desktop config changes at the next Code session start.
Desktop's Code tab reads `~/.claude.json` natively (nothing to sync there); the sync targets the
Claude tab (Cowork/Chat) in both the standard and 3P Desktop builds.

## Safety
The engine backs up any file before writing it and only ever edits the `mcpServers` block. On the very
first run it *merges* both sides (never deletes), so it can't wipe servers that exist on only one side.
