#!/usr/bin/env python3
"""Door contracts for the floor rollout (Task 7): hooks.json routes through the door
wrapper, and each door at a no-CLT base floor prints ONE reason (never SILENT, never a
download). Framework-free like tests/test_sync.py. Usage: python3 tests/test_doors.py
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WRAPPER = os.path.join(ROOT, "bin", "desktop-sync")
ENGINE = os.path.join(ROOT, "bin", "sync_code_desktop.py")
CLI_ENTRY = os.path.join(ROOT, "bin", "desktop-sync.py")


def hooks_json_commands():
    """The exact spawner lines, reconstructed as command + args (this hooks.json uses
    the command+args form, unlike command-string hooks)."""
    with open(os.path.join(ROOT, "hooks", "hooks.json"), encoding="utf-8") as f:
        doc = json.load(f)
    cmds = []
    for evs in doc["hooks"].values():
        for e in evs:
            for h in e.get("hooks", []):
                cmds.append(" ".join([h["command"]] + [str(a) for a in h.get("args", [])]))
    return cmds


def _no_python_env(home):
    """Worst spawner PATH: /usr/bin:/bin with DEVELOPER_DIR=/nonexistent makes
    /usr/bin/python3 fail (xcrun resolves DEVELOPER_DIR), which the door must detect
    instead of executing blindly; HOME is isolated so no private door-kit uv is found."""
    stub = os.path.join(home, "stub-bin")
    os.makedirs(stub, exist_ok=True)
    curl = os.path.join(stub, "curl")
    with open(curl, "w", encoding="utf-8") as f:
        f.write('#!/bin/sh\ntouch "$0.was-called"\n')
    os.chmod(curl, 0o755)
    env = {"PATH": stub + ":/usr/bin:/bin", "DEVELOPER_DIR": "/nonexistent",
           "HOME": home, "TMPDIR": home}
    return env, os.path.join(stub, "curl.was-called")


def _run(argv, env, stdin_text=None):
    return subprocess.run(argv, input=stdin_text, capture_output=True, text=True,
                          env=env, cwd=ROOT, timeout=60)


def _seed_configs(home, server="floor-foo"):
    """Minimal Code + Desktop configs so the engine has a real sync to do (the audit's
    CLT SILENT was the engine's CORRECT silence with nothing to sync — with a fixture it
    must print its [claude-sync] line). The Desktop path is per-platform (Linux Task 8):
    ~/Library/... on Darwin, else $HOME/.config/Claude (the callers drop XDG_CONFIG_HOME
    so the resolution is unambiguous)."""
    code = os.path.join(home, ".claude.json")
    if os.uname().sysname == "Darwin":
        desk_dir = os.path.join(home, "Library", "Application Support", "Claude")
    else:
        desk_dir = os.path.join(home, ".config", "Claude")
    os.makedirs(desk_dir, exist_ok=True)
    with open(code, "w", encoding="utf-8") as f:
        json.dump({"mcpServers": {server: {"command": "/bin/echo", "args": ["hi"]}}}, f)
    with open(os.path.join(desk_dir, "claude_desktop_config.json"), "w",
              encoding="utf-8") as f:
        json.dump({"mcpServers": {}}, f)
    return code, os.path.join(desk_dir, "claude_desktop_config.json")


def _isolated_home_env(home):
    """A deterministic env: HOME + TMPDIR isolated, and the platform-dependent Desktop
    path overrides off (on Linux they would move the config out of $HOME/.config)."""
    env = dict(os.environ, HOME=home, TMPDIR=home)
    env.pop("XDG_CONFIG_HOME", None)
    env.pop("CLAUDE_DESKTOP_CONFIG", None)
    return env


def test_hooks_json_routes_through_the_door():
    cmds = hooks_json_commands()
    if not cmds:
        return ["hooks.json registers no hook commands"]
    want = ('sh ${CLAUDE_PLUGIN_ROOT}/bin/desktop-sync --hook '
            '${CLAUDE_PLUGIN_ROOT}/bin/sync_code_desktop.py')
    bad = [c for c in cmds if c != want]
    if bad:
        return ["hooks.json commands must route through the door wrapper with the "
                "engine entry, got: %r (want %r)" % (bad, want)]
    return []


def test_hook_door_reason_path():
    """Spawn seam (macOS): the exact hooks.json command under the worst spawner PATH —
    hook mode prints ONE reason on stdout, exit 0, and never downloads (Do-not 9)."""
    home = tempfile.mkdtemp()
    env, curl_flag = _no_python_env(home)
    cmd = hooks_json_commands()[0].replace("${CLAUDE_PLUGIN_ROOT}", ROOT)
    r = _run(["sh", "-c", cmd], env, stdin_text='{"session_id":"doors"}')
    problems = []
    if r.returncode != 0:
        problems.append("hook door rc=%d (must be 0); stderr=%r" % (r.returncode, r.stderr))
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    if len(lines) != 1:
        problems.append("hook door must print exactly ONE reason line, got %d: %r"
                        % (len(lines), r.stdout))
    # kit >= 1.17.5 words the token "needs python:" (lowercase, colon) — pin the
    # version-bearing dependency name, not the kit's exact token casing
    for needle in ("Python >= 3.9", "xcode-select --install"):
        if needle not in r.stdout:
            problems.append("hook door reason must name the dependency and root-free "
                            "route; missing %r in %r" % (needle, r.stdout))
    if os.path.exists(curl_flag):
        problems.append("the hook door must never download (curl stub was invoked)")
    return problems


def test_hook_door_reason_once_per_session():
    home = tempfile.mkdtemp()
    env, _ = _no_python_env(home)
    env["DOOR_SESSION"] = "doors-once-test"
    first = _run([WRAPPER, "--hook", ENGINE], env, stdin_text='{"session_id":"doors"}')
    second = _run([WRAPPER, "--hook", ENGINE], env, stdin_text='{"session_id":"doors"}')
    problems = []
    if first.returncode != 0 or not first.stdout.strip():
        problems.append("first hook run must print the reason once (rc=%d, out=%r)"
                        % (first.returncode, first.stdout))
    if second.returncode != 0 or second.stdout.strip():
        problems.append("second hook run in the same session must stay silent "
                        "(rc=%d, out=%r)" % (second.returncode, second.stdout))
    return problems


def test_cli_door_reason_path():
    """Interactive door, no TTY, no interpreter: ONE reason on stderr, exit 1; never a
    download attempt (the uv offer needs a TTY — Do-not 9 holds here too)."""
    home = tempfile.mkdtemp()
    env, curl_flag = _no_python_env(home)
    r = _run([WRAPPER, "--help"], env)
    problems = []
    if r.returncode != 1:
        problems.append("cli door rc=%d (must be 1 without an interpreter)" % r.returncode)
    # kit >= 1.17.5 words the token "needs python:" (lowercase, colon) — pin the
    # version-bearing dependency name, not the kit's exact token casing
    for needle in ("Python >= 3.9", "xcode-select --install"):
        if needle not in r.stderr:
            problems.append("cli door stderr must name the dependency and root-free "
                            "route; got %r" % r.stderr)
    if r.stdout.strip():
        problems.append("cli door must not print to stdout on the reason path: %r" % r.stdout)
    if os.path.exists(curl_flag):
        problems.append("the cli door must not download without a TTY yes")
    return problems


def test_engine_mode_reason_path():
    """--engine mode (the skill's profile/project route): same CLI failure semantics —
    ONE reason on stderr, exit 1 — never the hook's exit-0 shape (a model-invoked
    command must SEE the failure)."""
    home = tempfile.mkdtemp()
    env, curl_flag = _no_python_env(home)
    r = _run([WRAPPER, "--engine", "profile"], env)
    problems = []
    if r.returncode != 1:
        problems.append("--engine rc=%d (must be 1 without an interpreter)" % r.returncode)
    if "Python >= 3.9" not in r.stderr:
        problems.append("--engine stderr must name the dependency and route: %r" % r.stderr)
    if os.path.exists(curl_flag):
        problems.append("--engine must not download without a TTY yes")
    return problems


def test_door_execs_cli_entry_when_python_present():
    """Happy path: with a Python on PATH the door finds it and door_execs the sibling
    CLI entry, which owns the parser — its --help prints the v2 CLI usage."""
    r = _run([WRAPPER, "--help"], dict(os.environ))
    problems = []
    if r.returncode != 0:
        problems.append("door rc=%d with a python present; stderr=%r"
                        % (r.returncode, r.stderr))
    if "claude-code-desktop-sync v2 CLI" not in r.stdout:
        problems.append("door must exec the real CLI entry: --help usage missing (%r)"
                        % r.stdout[:200])
    return problems


def test_door_engine_mode_runs_engine_subcommand():
    """--engine routes to the sibling engine: `profile` prints the active profile
    (default `full`) under an isolated HOME."""
    home = tempfile.mkdtemp()
    env = dict(os.environ, HOME=home, TMPDIR=home)
    r = _run([WRAPPER, "--engine", "profile"], env)
    problems = []
    if r.returncode != 0:
        problems.append("--engine profile rc=%d; stderr=%r" % (r.returncode, r.stderr))
    if "full" not in r.stdout:
        problems.append("--engine profile must print the active profile, got %r" % r.stdout[:200])
    return problems


def test_hook_door_syncs_when_configs_present():
    """The hook route runs the ENGINE for real: with both configs seeded in an isolated
    HOME it syncs and prints its [claude-sync] line on stdout, exit 0 — the audit's
    CLT-floor SILENT verdict was this engine's correct silence with NOTHING to sync."""
    home = tempfile.mkdtemp()
    env = _isolated_home_env(home)
    desk = _seed_configs(home)[1]
    r = _run([WRAPPER, "--hook", ENGINE], env, stdin_text='{"session_id":"doors"}')
    problems = []
    if r.returncode != 0:
        problems.append("hook door rc=%d with configs present; stderr=%r"
                        % (r.returncode, r.stderr))
    if "[claude-sync]" not in r.stdout or "floor-foo" not in r.stdout:
        problems.append("hook door must print the [claude-sync] sync line, got %r"
                        % r.stdout[:300])
    with open(desk, encoding="utf-8") as f:
        desk_cfg = json.load(f)
    if "floor-foo" not in desk_cfg.get("mcpServers", {}):
        problems.append("the engine must have synced floor-foo into the Desktop config")
    return problems


def test_hook_door_quiet_when_nothing_to_sync():
    """Empty isolated HOME: the engine's no-findings contract is SILENT exit 0 — the
    reason is ONLY for the missing-interpreter path."""
    home = tempfile.mkdtemp()
    env = _isolated_home_env(home)
    r = _run([WRAPPER, "--hook", ENGINE], env, stdin_text='{"session_id":"doors"}')
    problems = []
    if r.returncode != 0:
        problems.append("hook door rc=%d with nothing to sync" % r.returncode)
    if r.stdout.strip():
        problems.append("hook door must stay quiet when nothing is to report: %r" % r.stdout)
    return problems


def test_engine_stays_a_python_file():
    """The engine keeps its python3 shebang: install.py copies bin/sync_code_desktop.py
    by name to ~/.claude/desktop-sync/ and the standalone settings.json hook runs it as
    `<python> <installed path>` — a sh wrapper there would break that contract."""
    with open(ENGINE, encoding="utf-8") as f:
        first = f.readline().strip()
    if first != "#!/usr/bin/env python3":
        problems = ["engine must keep its python3 shebang, got %r" % first]
    else:
        problems = []
    return problems


def test_wrapper_sources_the_uv_library():
    # regression guard: door_need_uv lives in lib/door/door-uv.sh and is NOT defined by
    # door.sh — a wrapper that forgets to source it breaks the private-uv route with
    # "door_need_uv: not found" (summon-skills 0.5.0 lesson)
    with open(WRAPPER, encoding="utf-8") as f:
        wrapper = f.read()
    problems = []
    if "lib/door/door-uv.sh" not in wrapper:
        problems.append("wrapper must source lib/door/door-uv.sh")
    r = _run(["sh", "-c",
              '. "$1/lib/door/door.sh"; . "$1/lib/door/door-uv.sh"; '
              'command -v door_need_uv >/dev/null && echo LOADED', "sh", ROOT],
             dict(os.environ))
    if r.returncode != 0 or "LOADED" not in r.stdout:
        problems.append("sourcing both kit libraries must define door_need_uv: %r"
                        % (r.stdout + r.stderr))
    return problems


CHECKS = [("hooks.json routes through the door", test_hooks_json_routes_through_the_door),
          ("hook door reason path (no CLT, spawn seam)", test_hook_door_reason_path),
          ("hook door reason once per session (no CLT)", test_hook_door_reason_once_per_session),
          ("cli door reason path (no CLT, no TTY)", test_cli_door_reason_path),
          ("engine mode reason path (no CLT, no TTY)", test_engine_mode_reason_path),
          ("door execs the CLI entry when python is present",
           test_door_execs_cli_entry_when_python_present),
          ("door --engine runs the engine subcommand",
           test_door_engine_mode_runs_engine_subcommand),
          ("hook door syncs when configs are present",
           test_hook_door_syncs_when_configs_present),
          ("hook door quiet when nothing to sync", test_hook_door_quiet_when_nothing_to_sync),
          ("engine stays a python file (install.py contract)",
           test_engine_stays_a_python_file),
          ("wrapper sources the uv library", test_wrapper_sources_the_uv_library)]


def main():
    failures = []
    for name, fn in CHECKS:
        if os.uname().sysname != "Darwin" and "no CLT" in name:
            print("  SKIP: %s (the CLT-shim simulation is macOS-only)" % name)
            continue
        problems = fn()
        for p in problems:
            print("  FAIL: %s: %s" % (name, p))
        if not problems:
            print("  PASS: %s" % name)
        failures.extend(problems)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
