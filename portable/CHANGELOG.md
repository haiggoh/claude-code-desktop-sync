# Changelog

## 2.2.2 — Linux port (Task 8 pilot): platform branches for the macOS-only calls

### Added — Linux branches for every macOS-only call

- `core/windowdriver.py`: the darwin driver is no longer the only launcher.
  `select_driver` gains a `linux` platform branch and a new `_linux_driver`: with
  `DISPLAY`/`WAYLAND_DISPLAY` set it runs the first terminal emulator on PATH
  (`x-terminal-emulator`, `xterm`, `gnome-terminal`, `konsole`, `alacritty`, all
  taking `-e sh -c <cmd>`) with argv kept a LIST (shlex-quoted into the single
  `sh -c` string); with no GUI session or no emulator it prints ONE reason on
  stderr naming the missing piece and exits 1 — never a silent no-op. The launcher
  probe in `launch()` is now per platform (`osascript` on darwin, the emulator
  check happens inside the linux driver), and a platform with no driver at all
  gets ONE reason instead of the previous empty `request-error`. The kit's own
  `FAILED <reason>` line is forwarded to stderr when the vendored kit exits
  non-zero, so a failed darwin launch is no longer silent either.
- The vendored spawn kit (`lib/spawn/spawn.sh` — osascript / `open` / `launchctl`)
  is darwin-only by construction and is NOT edited (door-kit gate: hand-edits fail
  the release). Tests pin that the linux branch never reaches it: on Linux a fenced
  stub of every driver (`osascript`, `open`, `hc`, `launchctl`) stays uncalled, and
  a VM positive control with stub `xterm` + `osascript` on PATH runs the emulator
  and never touches osascript.

### Fixed — three suite defects the Linux port surfaced

- `tests/test_doors.py`: the seeded Desktop config path is now per platform
  (`~/Library/Application Support/Claude` on Darwin, `$HOME/.config/Claude`
  elsewhere, with `XDG_CONFIG_HOME`/`CLAUDE_DESKTOP_CONFIG` dropped from the test
  env so the engine's resolution is unambiguous) — on Linux the macOS path made
  the happy-path door check fail with an empty sync. The no-CLT reason-path
  checks (an xcrun-shim simulation that has no Linux equivalent — on Linux
  `/usr/bin/python3` is a real python) skip visibly on non-Darwin like their
  siblings.
- `tests/overhaul/test_portable.py`: the `dist/` gitignore probe (an unguarded
  `git` call) now asserts the `.gitignore` rule textually when git is not on
  PATH (the Debian 12 floor VM has no git and no admin route to install it).

### Verification (Task 8 receipts)

- macOS: `python3 tests/test_sync.py` EXIT:0, overhaul 135 tests OK EXIT:0,
  `python3 tests/test_doors.py` EXIT:0, `sh tests/test_doors.sh` 9/9 probes
  WORKS/REASON at the base and CLT floors (Task 7 floors unchanged).
- Linux (Debian 12 VM, python3 3.11.2, git absent): the same three suite commands
  all EXIT:0 (135 tests, 7 door passes + 4 visible macOS-only skips).
- RED first: the new tests fail on the old code (failures=2, errors=3 — silent
  request-error and no `_linux_driver`), the VM baseline suite was
  `FAILED (errors=1, skipped=2)`, the planted macOS-only call (`osascript -e …`)
  exits 127 on the VM, and three mutations of the branch (linux → `none`, silent
  GUI reason, osascript-on-linux) each turned the suite red.

## 2.2.1 — M2 QC fix: identity scrub in the kit driver

### Fixed — the darwin kit driver scrubbed nothing (M2 cross-repo QC, 2026-12-14)

- `core/windowdriver.py::_terminal_app_driver` passed the full `os.environ` to the vendored
  spawn kit, so a window opened from a running Claude Code session inherited the parent's
  identity vars (`CLAUDECODE`, `CLAUDE_CODE_SESSION_ID`, ...) — every other opener in the
  plan scrubs them. The driver now scrubs the plan-wide 11-var `SESSION_IDENTITY_VARS`
  before invoking the kit. Behavioral test (fake kit child env dump) proves the vars no
  longer reach the child: red before, green after.

## 2.2.0 — native-surface spawning via the vendored spawn kit (K9b desktop-sync)

### Added — the darwin window opens on the caller's own surface

- `core/windowdriver.py`'s darwin driver (`_terminal_app_driver`) now opens the window
  through the vendored spawn kit (`lib/spawn/spawn.sh open --surface auto`, vendored from
  run-to-completion 1.17.4 via door-kit alongside the existing `lib/door`; never
  hand-edited): a Herdr tab when the terminal id is live, Terminal otherwise. argv stays a
  LIST handed whole behind `--`, so no caller-side quoting is needed — the kit
  shell-quotes each word. The win32 and none drivers are unchanged (asserted by tests).
- The release gate (`.rtc/pre-flight.sh`) re-checks BOTH kits' checksums and staleness
  against the rtc source (`door-kit check --kit door|spawn --against "$RTC_ROOT" .`):
  exit 1 hand-edited/missing, 3 stale, 4 rtc source unavailable all FAIL the release.
  `portable/` carries `lib/spawn` and is gate-checked fresh.

### Fixed — three defects found by the independent review (2026-12-14)

- **Ship gate rc (HIGH):** the gate ran `if ! door-kit check …; then _rc=$?` — the
  inverting `!` makes `$?` 0 there, so a hand-edited or stale kit printed FAILED and still
  exited 0, i.e. the release would ship. Captured with `|| _kit_rc=$?`;
  `test_ship_gate_propagates_a_failing_door_kit_rc` (fake RTC_ROOT, door-kit exits 3)
  proves the gate now exits 3 — red before (0), green after.
- **Kit without +x:** a present-but-not-executable `spawn.sh` raised an unhandled
  `PermissionError` instead of the 127 missing-kit path (same guard as the other
  consumer repos); now returns 127 with a named message.
- **Hostile argv pinned:** `SpawnKitDriverTests` drives `"`, `\`, `$HOME`, `` `id` ``,
  `;` and spaces through the kit into the sink record and asserts the words arrive intact.

### Verification

- Full `test_cmd` green: `tests/test_sync.py`, `unittest discover` (16 kit tests incl.
  the three new guards), `tests/test_doors.py`; `.rtc/pre-flight.sh` exits 0 with the rtc
  source present; `python_floor` 3.9 / `shell_floor` 3.2 doors green.

## 2.1.2 — 2026-12-14 — door-kit shim no longer loops on itself

### Fixed
- **`bin/door-kit` can no longer exec itself.** The shim ended in a bare `exec door-kit "$@"`; when it or another plugin's identical shim came first on PATH it re-exec'd itself forever and a ship's `door-kit check` gate hung with no output (2026-12-13: 17 min). It is now a verbatim copy of run-to-completion's `install/door-kit-shim.sh` (1.17.4; cmp-verified): it skips its own directory and every `door-kit` on PATH carrying the `shim to the door-kit tool` marker, execs the first real tool, exits 127 with one line when only shims are found.
- Verified in this repo: two old-style shims first on PATH -> real tool rc 0 in under 1 s; `bin/door-kit check .` passes in under 1 s; old shim under the same PATH still hangs (timeout rc 124); shims-only PATH -> 127 immediately.

## 2.1.1

### Fixed — dependency floor: every door works or prints ONE reason (never crashes silently)

- The SessionStart hook no longer runs `python3` directly. `hooks.json` now routes through the
  new **`bin/desktop-sync` sh door wrapper** (vendored `lib/door` kit, run-to-completion):
  `/bin/sh` + bash 3.2 safe, and it never executes Apple's `/usr/bin/python3` installer shim.
  Without a usable Python ≥ 3.9 the hook prints ONE reason once per session (naming
  `xcode-select --install` and the private-Python route) and exits 0, so the session never
  breaks; a hook never downloads or installs anything.
- `bin/desktop-sync` (v2 CLI) is now that sh door wrapper; the Python entry moved to
  `bin/desktop-sync.py` (byte-identical behaviour). Without Python: ONE reason on stderr,
  exit 1; on a TTY it offers the root-free uv fetch ONCE per session (size named), remembered.
  New `--engine` mode routes the skill's profile/project subcommands through the same floor
  check. A private uv-fetched Python from an earlier interactive run is reused without asking.
- The engine `bin/sync_code_desktop.py` is UNCHANGED (the standalone `install.py` route copies
  it by name and its hook runs it with your interpreter — contract pinned by a test).
- `skills/desktop-sync/SKILL.md`: the plugin-install v2-CLI path was dangling in 2.1.0
  (`${CLAUDE_SKILL_DIR}/scripts/desktop-sync` does not exist in the host layout) — it now names
  the door (`${CLAUDE_SKILL_DIR}/../../bin/desktop-sync`, invoked with `sh`), and every command
  line in the skill is floor-safe.
- Floors DECLARED and gate-verified (`rtc-ship.sh --test-only`: `python floor (3.9): pass`,
  `shell floor (bash 3.2): pass`): `rtc-ship.json` pins `python_floor "3.9"` +
  `shell_floor "3.2"` with the door tests as the floor commands. README gains
  `## Requirements and floor` (feature | needs | on the floor | root-free route).
- New door tests: `tests/test_doors.py` (11 checks, framework-free) + `tests/test_doors.sh`
  (9 floor-sandbox probes incl. via-symlink, broken-install, partial-kit, bare-relative-link,
  and CLT-floor probes where the hook really syncs a seeded fixture). RED-first: all probes
  reproduced the audit's CRASH/SILENT verdicts on the pre-fix doors; the kit guard and the
  once-per-session reason were mutation-checked RED. Portable build (transform_version 2)
  ships the door + kit to `scripts/` and `skills/<s>/scripts/` with NO content rewrite (the
  door derives its entries as siblings of its own path).

## 2.1.0

### Added — on-demand MCP loading: profiles and per-project scope
- Servers in the Code config may carry `"x-cds-profile": "<name>"`. Only the ACTIVE profile's
  tagged servers are written to the Desktop configs. The active profile lives in
  `~/.claude/desktop-sync/active-profile` (default `full` = everything on, i.e. 2.0.x behaviour,
  fully backward compatible). Switch with `sync_code_desktop.py profile <name>`;
  `profile` alone shows the active one; `profile <name> --dry-run` prints the plan and writes
  NOTHING. Profile names are free-form — align them with the Code launch profiles
  (`~/.claude/launch-profiles/lean-cloud-general.json` → `profile lean-cloud`).
- Switching profiles removes now-inactive servers from the Desktop configs ONLY — never from
  `~/.claude.json` — and drops them from the per-target snapshots, so the three-way merge can
  never read them as "deleted" and touch Code (regression-tested with a byte-identity check;
  mutation-checked: keeping them in the snapshot goes RED).
- `sync_code_desktop.py project move <server> <dir>` moves a server from the global Code config
  into `<dir>/.mcp.json` (Claude Code project scope; config backed up + atomic write). The next
  global sync removes it from the Desktop configs via the normal snapshot path.
  `project show <dir>` lists a project's servers.
- Note: whether the Cowork VM honours a `.mcp.json` inside an attached folder is undocumented —
  probe in Desktop before relying on it (Settings → Developer → Edit Config shows the global file).

## 2.0.3

### Added — third-party ("3P") Claude Desktop builds; multi-target sync
- The engine now discovers every Desktop config target whose file exists and syncs each in one
  run under one lock: the standard build (`Claude/` per platform) **and** 3P builds (`Claude-3p/` —
  macOS `~/Library/Application Support/Claude-3p/`, Windows `%LOCALAPPDATA%\Claude-3p\` incl. the
  MSIX package path, Linux `$XDG_CONFIG_HOME/Claude-3p/`). **Policy:** sync every EXISTING
  candidate, so both Desktop modes stay consistent; `CLAUDE_DESKTOP_CONFIG` still pins exactly one
  target. `--help` lists the discovered targets on this machine.
- Each target keeps its OWN snapshot: the standard target keeps `last-sync-state.json` (no
  migration); the 3P target uses `last-sync-state-3p.json`. A target with no snapshot syncs purely
  additively — reusing the standard snapshot against an empty 3P config would have made the
  three-way merge read every synced server as "deleted in Desktop" and remove it from
  `~/.claude.json` (regression-tested: `test_3p_first_sync_is_additive_never_deletes_code`,
  mutation-checked).
- Output lines carry the target label (e.g. `[3P Desktop]`); the Code config is re-loaded before
  each target, so a deletion in Code reaches every target in one run, and a Desktop-side add
  converges across targets via Code within two runs.
- Docs rescoped: Desktop's **Code tab** reads `~/.claude.json` natively and needs nothing from this
  tool; what it syncs is the **Claude tab** (Cowork/Chat), which reads Desktop's own config file —
  standard and 3P builds alike.

### Fixed — independent cross-family review dispatch (free-lane validator, 2026-11-18)
- Backup filenames now carry the target label (e.g. `3P-Desktop-claude_desktop_config.json.<stamp>.bak`):
  previously every target's config shares one basename and the stamp is only second-resolution, so two
  targets writing in the same run silently overwrote each other's pre-run backup — the safety net broke
  exactly in multi-target runs.
- The manual-steps header keeps its `[target]` label (the `(NEW)` marker no longer clobbers it), the
  Code-config note line is target-tagged, and the Code-derived Connectors/skills reminders print once per
  run instead of once per target.
- One broken target no longer aborts the remaining targets: each `_run` is wrapped per target (its
  buffered output is flushed on error), and a valid-JSON-but-wrong-shape state file is treated as
  corrupt (skip with a message) instead of crashing `reconcile`.
- `release_lock()` only unlinks the lock file if it still holds our pid (a stale-reclaimed lock is left
  alone); a relative `XDG_CONFIG_HOME` is ignored per the XDG spec.
- New regression tests: per-target backup names, manual-header label + dedupe, wrong-shape-state isolation.

## 2.0.2

### Fixed
- `bin/sync_code_desktop.py`, `install.py`, `uninstall.py` now parse arguments before doing
  anything: `--help`/`-h` prints usage and exits 0, an unknown flag exits 2 with usage on
  stderr — previously `--help` ran a real sync/install/uninstall. The no-arg hook route is
  unchanged (regression-tested). Fixes waypoint `cds-legacy-engine-ignores-help`.

## 2.0.1

### Fixed — bare `desktop-sync` in a terminal showed nothing and looked dead (user report 2026-11-13)
- The plain menu printed through bare `stdout.write`: no newline per line and no flush, so the
  title, the options and the prompt sat unseen in the terminal's line buffer while the menu
  waited for input; on the first keypress it dumped as one run-on line. Every menu line now ends
  with a newline and is flushed, and every read flushes first.
- Why tests stayed green: the menu test passed a discarding `print_fn`, so what the menu SHOWS was
  never asserted. New delivery-level test runs the real `bin/desktop-sync` on a PTY and requires
  the title and each option on its own line BEFORE any input (macOS/Linux; mutation-checked).
- `portable/` rebuilt (it carries its own `core/`).

### Added — get-haiggoh family contract (get-haiggoh `docs/menu-spec.md`)
- `desktop-sync --menu-spec` (the FLAG the consumer probes) returns the same pure menu-spec v1
  JSON as the `menu-spec` subcommand. 2.0.0 only had the subcommand, so get-haiggoh's probe got
  `unknown command` (rc 2) and could not show the menu.
- `desktop-sync --return-to get-haiggoh` opens the menu with `👨🏻‍💻 Back to Get Haiggoh` as the
  LAST item (absent when launched standalone); choosing it returns to get-haiggoh, running
  nothing. Any other `--return-to` value exits 2.
- Contract test validates our spec with get-haiggoh's OWN `menuspec.validate` (skips loudly when
  no get-haiggoh source is present, e.g. CI; `GET_HAIGGOH_SRC` points at one). Both new tests
  mutation-checked.

## 2.0.0

**v2 overhaul (2026-11-13).** A compatibility/reconciliation product on top of the unchanged legacy
engine: a new `desktop-sync` CLI + dependency-free menu (`menu-spec` v1), a deterministic builder that
turns unchanged Code plugins — and this plugin itself — into a Chat/Cowork-installable `portable/`
package (no top-level `bin/`, same manifest name), a host-management guard, read-only inventory, a
pure planner, lifecycle/recovery, selected-record export/import and a hardened MCP reconciler.
**Unchanged:** `hooks/hooks.json`, `bin/sync_code_desktop.py` (the SessionStart engine), `install.py`,
`uninstall.py` — existing Code installs behave exactly as 1.0.3 at session start.

**Evidence, stated honestly:** fixture-tested on macOS/Linux/Windows CI (legacy + 116 overhaul tests)
and two independent review rounds; the Terminal.app window driver was qualified live. **NOT TESTED
live:** uploading the portable zip to claude.ai, its behaviour in Chat/Cowork, and account-sync
coexistence with the Code install — those surfaces are reported as fixture-tested, never
runtime-qualified, until you run the live checks (docs/V2-OVERVIEW.md).

The phase-by-phase detail follows. Phase 1 of the v2 overhaul:

### Fixed
- Legacy test runner is now fully isolated: each engine subprocess gets a sandbox
  `HOME`/`USERPROFILE` and a restricted `PATH`, and leaky env vars are stripped
  first — case-insensitively, because Windows stores `Path`/`UserProfile` in mixed
  case and a case-sensitive filter let the real ones survive (caught by CI
  windows-3.12 run 43315625862; `ntpath.expanduser` prefers `USERPROFILE` over
  `HOME`). New `home-isolation` / `path-isolation` / `case-insensitive filter`
  regression tests prove the engine reads only the sandbox (red before each fix,
  green after; mutation controls re-confirmed red).

### Added
- `tests/overhaul/` stdlib harness (`python3 -m unittest discover -s tests/overhaul -p 'test_*.py'`):
  rooted env builder, a launch guard that REFUSES any tool run whose writable paths
  escape the test root, and write-purity snapshots. Contract tests included; the
  guard's negative control was shown failing, then restored passing.

### CI
- Legacy Python 3.8 job now runs in a pinned `python:3.8` container (setup-python has
  no 3.8 x64 manifest for ubuntu-latest 26.04) — 3.8 support kept, not dropped.
- `fail-fast: false` so one job cannot cancel the matrix; separate latest-runtime
  (3.14) job; the overhaul suite runs alongside the legacy runner.
- Actions bumped to the `@v7` majors (Node 24 native), clearing the Node-20
  deprecation warning the `@v4`/`@v5` majors triggered.

### Added (Phase 2 — packaging boundary, C1 Option B)
- `scripts/build-portable.py`: deterministic stdlib builder for the committed
  `portable/` package (same manifest name, no top-level `bin/`, hook scripts in
  `scripts/`, skill scripts in `skills/<s>/scripts/`, copies never symlinks),
  the `dist/<name>-portable.zip` artifact (gitignored, manifest at zip root,
  byte-deterministic), and `portable/PORTABLE-BUILD.json`
  (schema `haiggoh-portable-build/1`). `--check` verifies freshness; `--help`
  and unknown-flag exit codes tested. `--source-commit` keeps the builder
  git-free in sandboxes; `source_commit` is masked in freshness comparisons
  (it is always the parent commit) but verified against repo history when git
  is available.
- `.gitattributes` (`* text=auto eol=lf`, `*.zip -text`): checkouts are
  byte-identical on every platform so portable hashes match (Windows CI
  autocrlf would otherwise break them).
- `core/hostguard.py`: host-management writes require a verified multi-signal
  grant (code-session + plugin-root + desktop platform + TTY + existing
  `~/.claude.json`); cloud lookalikes, missing files, forged grants, and
  outside-root targets are all refused (mutation-tested).
- `core/automodes.py`: frozen auto-action modes (plan §5.8).
- `docs/PACKAGE-MAP.md`: source→host→portable→installer→hook→skill→test→shortcut
  map, entry-point contract, boundary rules, component verdicts.
- CI runs `scripts/build-portable.py --check` in every matrix job.
- Tests: `tests/overhaul/` now 20 tests (harness, hostguard, portable builder);
  freshness negative control proven (mutated file → `--check` exit 1 → rebuild
  → exit 0, byte-identical).

### Phases 6–13 (same unreleased branch)
- `core/capability.py` (evidence levels per surface; runtime-qualified requires a live receipt),
  `core/distribution.py` + `core/coexistence.py` (artifact readiness, pending account steps,
  active-version verify, same-name shadowed / distinct-name double-run refused),
  `core/lifecycle.py` (owned locks, verified backups, 0600 temps, journal, recovery),
  `core/records.py` (allowlisted records, revision-protected proposals, tombstones, offline
  never deletes), `core/mcp.py` (hardened v2 MCP sync — edit/delete conflict fixed, typed
  snapshot, partial-journal), `core/menu.py` + `core/cli.py` + `bin/desktop-sync` (numbered
  menu, pure menu-spec v1, exit codes 0–5), `core/windowdriver.py` (bundled nonprivileged
  Terminal.app launcher, per-launch receipts — runtime-qualified on darwin 2026-11-13),
  skill rewired to the v2 CLI with a single resolved route (no stderr-suppression fallback),
  portable package now carries `core/` + the skill-invoked CLI entry.
- Phase 12: full offline journeys chained end-to-end (111 overhaul tests + legacy runner green).
- Docs: `docs/V2-OVERVIEW.md`, `docs/PACKAGE-MAP.md`, link-integrity test.
- `rtc-ship.json` test_cmd now runs both suites. Nothing is released; version bump happens
  only at an authorized ship.

## 1.0.3

### Changed
- The plugin description (plugin.json, and the marketplace listing it feeds) is rewritten to describe
  the plugin's full current capabilities.

