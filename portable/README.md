# claude-code-desktop-sync

Keep **Claude Code** and **Claude Desktop** in sync. Add or change an MCP server in one, and it is
mirrored to the other automatically — no manual copy-paste, no drifting configs. For everything that
*can't* be synced (a hard platform limit), the tool tells you the exact manual step instead of failing
silently.

It installs on a **vanilla** Claude Code + Claude Desktop setup, merges cleanly into existing config
(never clobbers), backs up before every change, and is fully reversible.

## What it does

- ✅ **Auto-syncs stdio MCP servers both ways** between `~/.claude.json` (Code) and Claude Desktop's
  config file. Relative launchers like `npx` are rewritten to absolute paths for Desktop (which has no
  shell `PATH`).
- ⚠️ **Detects HTTP / header-auth MCP servers** (e.g. a PAT-authenticated `github` connector) that
  *can't* live in the Desktop config file, and prints the one-time manual step (Desktop → Connectors UI).
- ❌ **Clearly documents what is not syncable** — skills, memory, settings, extensions, and
  sessions/conversations live in separate stores the two apps don't share.
- 🖥️ **Covers both Desktop builds and tabs** — the sync target is Desktop's **Claude tab**
  (Cowork/Chat), which reads Desktop's own config file: the standard build (`Claude/`) and
  third-party "3P" builds (`Claude-3p/`, incl. the Windows MSIX path), each with its own sync
  snapshot. Desktop's **Code tab** reads `~/.claude.json` natively and needs nothing from this tool.

Runs automatically via a Claude Code **SessionStart hook**, and stays silent unless something changed.

> **Why not everything?** Claude Desktop is a separate application that does not read Claude Code's
> files, hooks, or memory. Only configuration that lives in a **file both apps read** (the MCP server
> list) can be synced automatically. See [`docs/SYNC-REFERENCE.md`](docs/SYNC-REFERENCE.md) for the full
> matrix and the reasoning.

## Requirements and floor

Floor-tested 2026-12-13 (dependency-floor rollout): every door was probed on an untouched macOS
base floor (no Command Line Tools, curated base PATH) and at the CLT floor (`/usr/bin/python3`
3.9, `/bin/bash` 3.2). `tests/test_doors.sh` asserts the verdicts (never a skip), and
`rtc-ship.json` declares `python_floor: "3.9"` + `shell_floor: "3.2"`, gate-verified by
`rtc-ship.sh --test-only`.

| Feature (door) | Needs | On the floor (macOS) | Linux | Root-free route |
|---|---|---|---|---|
| SessionStart hook (`hooks.json` → `sh bin/desktop-sync --hook <engine>`) | Python ≥ 3.9 | WORKS — with no usable Python it prints ONE reason once per session on stdout, exit 0; the session never breaks, and it never downloads or installs | WORKS / REASON (same sh door; on Linux `/usr/bin/python3` is a real python, so the reason appears only when no python3 exists) | Command Line Tools (`xcode-select --install`) on macOS, your distro's `python3` on Linux, or run `bin/desktop-sync` once on a terminal to fetch a private Python via uv (~20 MB, no admin rights) |
| `bin/desktop-sync` v2 CLI (menu, status, plan, mcp, …) | Python ≥ 3.9 | REASON on stderr, exit 1 (non-TTY); on a TTY it offers the private-Python fetch once per session | same (REASON / TTY fetch) | same as above |
| `bin/desktop-sync --engine` (skill's profile / project route) | Python ≥ 3.9 | REASON on stderr, exit 1 | same | same as above |
| The sync itself (engine, stdlib only) | Python ≥ 3.9 | syncs + prints its `[claude-sync]` line when there is something to sync; silent when nothing changed | WORKS — the Desktop config path is resolved per platform: `~/Library/Application Support/Claude` on macOS, `~/.config/Claude` (`$XDG_CONFIG_HOME`) on Linux, `%APPDATA%\Claude` on Windows | CLT or the private-Python fetch |
| Window launch (`core/windowdriver.py`, native surface) | macOS: `osascript` via the vendored spawn kit · Windows: `cmd /c` · Linux: a terminal emulator + GUI session | WORKS (the kit opens a Herdr tab or a Terminal window) | WORKS with `DISPLAY`/`WAYLAND_DISPLAY` and an emulator on PATH (`x-terminal-emulator`, `xterm`, `gnome-terminal`, `konsole`, `alacritty`); otherwise ONE reason on stderr naming the missing piece. The vendored spawn kit is darwin-only by design (its osascript/launchctl surface) and is never invoked on Linux | the emulator comes from the distro (admin route; informational only — the launch is not floor-required) |
| Standalone `install.py` route (`~/.claude/desktop-sync/`) | your own `python3` (the installer is a `.py` you run yourself) | not floor-safe by construction — the plugin route is the floor-safe one | same (works wherever your own python3 does) | `/plugin install claude-code-desktop-sync@haiggoh` |
| Profiles + per-project `.mcp.json` (2.1.0 feature) | stdlib only | WORKS at the floor (same interpreter as the engine) | WORKS (same interpreter as the engine) | — |

Full compatibility at the floor: **yes** — every door works or prints ONE reason naming the
root-free route; nothing skips quietly. Floor-tested on macOS, and the Linux port (Task 8
pilot) is verified on a Debian 12 VM: the full suite is green there (`test_sync` + overhaul
135 tests + door tests all EXIT:0) and every macOS-only call either has a Linux equivalent
(`xdg`-style config paths, terminal emulator for the window launch) or ONE named reason —
the vendored spawn kit's osascript surface stays darwin-only and is never reached on Linux.
On Windows, use the standalone `install.py` route (the
floor contract above is macOS/Linux; the installer resolves whichever interpreter you have).

- Claude Code and/or Claude Desktop installed (the sync is a no-op if only one is present).
- **Python ≥ 3.9** (standard library only — no pip installs) for anything above; the doors
  locate it or tell you how to get it without admin rights.
- macOS, Windows (standalone route), or Linux.

## Install

### Option A — as a Claude Code plugin (recommended)

This repo is a Claude Code plugin, part of the `haiggoh` marketplace (catalog now hosted
at [haiggoh/get-haiggoh](https://github.com/haiggoh/get-haiggoh), not here). From inside
Claude Code:

```
/plugin marketplace add haiggoh/get-haiggoh
/plugin install claude-code-desktop-sync@haiggoh
```

That's it — the plugin registers the `SessionStart` hook itself (no files copied into your
`settings.json`) and ships a companion skill. Restart Claude Code (and Claude Desktop, if it was open)
so each app reloads its config.

### Option B — standalone (no plugin system)

If you'd rather just wire the hook directly into your own config:

```bash
git clone https://github.com/haiggoh/claude-code-desktop-sync.git
cd claude-code-desktop-sync
python3 install.py          # or: python3 install.py --dry-run
```

The standalone installer:
1. Copies the engine to `~/.claude/desktop-sync/sync_code_desktop.py`.
2. Adds a `SessionStart` hook to `~/.claude/settings.json` (merged into any existing hooks).
3. Adds a marker-bounded instruction block to `~/.claude/CLAUDE.md` so Claude Code sessions know the
   sync rules and always surface manual steps.
4. Runs an initial sync.

Restart Claude Code (and Claude Desktop, if it was open) so each app reloads its config.

## The companion skill

The plugin bundles a model-invoked skill, `desktop-sync`, for on-demand help — run a sync now, check
what is/isn't syncing, or troubleshoot a missing server. Invoke it with
`/claude-code-desktop-sync:desktop-sync`, or just ask Claude in natural language (e.g. "sync my MCP
servers to Desktop" / "why isn't my github connector in Desktop?") and it loads automatically.

## Usage

Once installed there's nothing to do — it runs at each Code session start. To sync on demand:

- **Plugin install (Option A):** ask Claude to "sync my MCP servers to Desktop", or invoke the
  companion skill `/claude-code-desktop-sync:desktop-sync`. The engine lives in the versioned plugin
  cache (e.g. `~/.claude/plugins/cache/haiggoh/claude-code-desktop-sync/<version>/bin/sync_code_desktop.py`),
  so don't hardcode its path — the skill resolves it for you.
- **Standalone install (Option B):** run the copied engine directly:

  ```bash
  python3 ~/.claude/desktop-sync/sync_code_desktop.py
  ```

Example output when you've added a server in Code:

```
[claude-sync] [Desktop] updated Desktop config ~/Library/Application Support/Claude/claude_desktop_config.json  (backup: ~/.claude/desktop-sync/backups/Desktop-claude_desktop_config.json.20260701-183531.bak)
  [Desktop] + added to Desktop: my-new-server
```

## On-demand loading: profiles & per-project (2.1.0)

Desktop reads its MCP config file at startup and has no "lean launch" flag like Code's
`--strict-mcp-config`, so 2.1.0 adds two switches at the config level:

- **Profiles.** Tag a server in `~/.claude.json` with `"x-cds-profile": "creative"`, then run the
  engine's `profile lean` — the Desktop configs keep only untagged servers plus the active
  profile's servers; switching back to `full` re-adds them. A profile switch never modifies
  `~/.claude.json` (byte-identical, regression-tested). Preview with `profile <name> --dry-run`
  (zero writes). Align profile names with your Code launch profiles
  (`~/.claude/launch-profiles/lean-cloud-general.json` → `profile lean-cloud`).
- **Per-project.** `project move blender ~/ClaudeWorkspace/my-project` moves the server into that
  project's `.mcp.json`, so only sessions in that project load it in Claude Code. Whether the
  Cowork VM honours a `.mcp.json` in an attached folder is undocumented — probe in Desktop.

## Conflict handling

Reconciliation is **per-server and content-based** (a snapshot of the last-synced value on each side),
never timestamp-based. For each server: a change on exactly one side is propagated to the other; an add
is mirrored; a delete (present in the snapshot, now gone) is mirrored. If the **same server was changed
differently on both sides**, it is a **conflict**: both sides are left **untouched** and reported by
name for you to resolve — nothing is silently overwritten. A name that is a stdio server in one app but
an HTTP/connector in the other is likewise held and reported (so a connector and its token are never
clobbered). On the first run, servers present on only one side are added to the other (a safe union —
nothing is deleted).

## Safety

- Backs up every file before writing it (timestamped, under `~/.claude/desktop-sync/backups/`; mode
  `600` since `~/.claude.json` may hold a plaintext token).
- Only ever changes the `mcpServers` block — all other keys and values are preserved (the file is
  re-serialized with 2-space indentation and `ensure_ascii=False`, so values are kept but original
  whitespace/formatting is normalized).
- The hook never raises: if anything goes wrong it exits cleanly so it can't block a session from
  starting.

## Uninstall

```bash
python3 uninstall.py           # remove hook + CLAUDE.md block
python3 uninstall.py --purge   # also delete ~/.claude/desktop-sync
```

## How it works

See [`docs/SYNC-REFERENCE.md`](docs/SYNC-REFERENCE.md) for config locations, the full sync matrix,
conflict rules, and the backup/restore procedure.

## v2 overhaul (unreleased, branch `feat/v2-overhaul`)

The plugin is growing into a compatibility/reconciliation product: a read-only inventory, a pure
planner, a deterministic builder for legacy/offline plugins, a hardened MCP reconciler, selected
records, a numbered menu + `menu-spec` v1, and a bundled window driver — all stdlib, all behind
the `desktop-sync` CLI (`bin/desktop-sync`). See [`docs/V2-OVERVIEW.md`](docs/V2-OVERVIEW.md) and
[`docs/PACKAGE-MAP.md`](docs/PACKAGE-MAP.md). The legacy engine, installer, hook, and skill name
are unchanged.

## License

MIT — see [LICENSE](LICENSE).

---

*Not affiliated with Anthropic. "Claude" is a trademark of Anthropic. This is a community tool.*
