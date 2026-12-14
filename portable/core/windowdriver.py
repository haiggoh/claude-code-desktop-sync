"""core.windowdriver — bundled nonprivileged window launcher (plan §6.3/§6.4).

Reuse-first: an installed helper is only used through a qualified adapter;
otherwise this repo's OWN nonprivileged launcher runs (no sudo-named helper, no
password banner, no personal ~/.claude/scripts dependency). On darwin the window
is opened by the vendored spawn kit (lib/spawn/spawn.sh, `open --surface auto`):
the same surface as the caller — a Herdr tab when the terminal id is live,
Terminal otherwise — and the kit owns the AppleScript and its quoting. The shell
layer stays a pure argv LIST (never joined), handed to the kit whole. On Linux
(Task 8 port) the vendored kit (osascript/open/launchctl — macOS-only) is never
invoked: _linux_driver opens the window through a terminal emulator instead and
prints ONE reason when there is no GUI session or no emulator. On Windows the
driver stays cmd /c.

Per-launch receipts (plan §6.4): unique unpredictable launch ID, exclusively
created private receipt dir with a .owned marker, atomic receipt file written
by the launched wrapper, validated for matching launch id + freshness.
Distinct states: prepared / request-error / request-accepted / not-verified /
frontend-started / exited. Bounded wait labelled NOT_VERIFIED (not necessarily
failed). No auto-relaunch on uncertain acceptance; never kills a terminal this
process did not open.

Stdlib only; Python 3.8 compatible.
"""

import json
import os
import secrets
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RECEIPT_VERSION = 1

# Linux terminal emulators tried in order; all accept `-e sh -c <cmd>`.
LINUX_TERMINAL_EMULATORS = ("x-terminal-emulator", "xterm", "gnome-terminal",
                            "konsole", "alacritty")

# The plan-wide session-identity set (11 vars; mirrors motion-pipeline util.leaked_vars and
# get-haiggoh_core.SESSION_IDENTITY_VARS — M2 QC 2026-12-14): a window opened from a running
# session must not inherit the parent's identity.
SESSION_IDENTITY_VARS = (
    "CLAUDECODE", "CLAUDE_PID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PROJECT_DIR", "CLAUDE_ENV_FILE",
    "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_CHILD_NOTES_DIR",
    "CLAUDE_CODE_SESSION_ATTENDED")


class ReceiptError(Exception):
    pass


class LaunchResult:
    def __init__(self, state, launch_id, receipt_dir, relaunches=0):
        self.state = state
        self.launch_id = launch_id
        self.receipt_dir = receipt_dir
        self.relaunches = relaunches


def new_launch_id():
    return secrets.token_hex(16)


def new_receipt_dir(parent, launch_id):
    """Exclusively created private per-launch receipt dir (mkdir, exist_ok=False
    => collision raises), marked owned."""
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    rdir = parent / launch_id
    try:
        os.mkdir(str(rdir), 0o700)  # exclusive: FileExistsError on collision
    except FileExistsError:
        raise ReceiptError("receipt dir %s already exists" % rdir) from None
    marker = rdir / ".owned"
    fd = os.open(str(marker), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.write(fd, ("launch %s\n" % launch_id).encode())
    os.close(fd)
    return rdir


def write_receipt(rdir, receipt):
    """Atomic versioned receipt write."""
    receipt = dict(receipt)
    receipt["receipt_version"] = RECEIPT_VERSION
    rdir = Path(rdir)
    tmp = rdir / "receipt.json.tmp"
    tmp.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, rdir / "receipt.json")


def validate_receipt(rdir, launch_id, max_age=300):
    """Receipt must match the launch id and be fresh; foreign/stale/symlink
    receipts are rejected. ID is correlation, not proof of a trustworthy host."""
    rdir = Path(rdir)
    if rdir.is_symlink():
        raise ReceiptError("receipt dir is a symlink — refused")
    rp = rdir / "receipt.json"
    if rp.is_symlink() or not rp.is_file():
        raise ReceiptError("no receipt file")
    try:
        doc = json.loads(rp.read_text(encoding="utf-8"))
    except Exception as e:
        raise ReceiptError("receipt unreadable: %s" % e) from None
    if doc.get("launch_id") != launch_id:
        raise ReceiptError("receipt launch id mismatch (foreign receipt)")
    if doc.get("receipt_version") != RECEIPT_VERSION:
        raise ReceiptError("unknown receipt version %r" % doc.get("receipt_version"))
    age = time.time() - float(doc.get("started_at", 0))
    if age > max_age or age < -5:
        raise ReceiptError("receipt stale (age %.0fs > %ds)" % (age, max_age))
    return doc


def shell_argv_list(argv):
    """The shell layer is always a LIST — never joined into a string."""
    return [str(a) for a in argv]


def select_driver(platform, has_launcher):
    """has_launcher: a native surface launcher exists (osascript on darwin). Linux
    always gets the linux driver — it probes GUI + emulator itself and prints ONE
    reason when neither exists, so a launch never silently no-ops (Task 8)."""
    if platform == "darwin":
        return "terminal-app" if has_launcher else "none"
    if platform == "win32":
        return "windows-terminal"
    if platform.startswith("linux"):
        return "linux-terminal"
    return "none"  # other unix/headless: fallback reason in launch() (plan §6.4)


def _spawn_kit_path():
    """The vendored spawn kit, resolved next to this repo (never a hardcoded path):
    core/ sits directly under the repo root, which carries lib/spawn/."""
    return Path(__file__).resolve().parents[1] / "lib" / "spawn" / "spawn.sh"


def _terminal_app_driver(argv, cwd, receipt_dir, launch_id):
    """K9b: open on the caller's native surface through the vendored spawn kit
    (`lib/spawn/spawn.sh open --surface auto`) — a Herdr tab when the terminal id
    is live, Terminal otherwise; the kit owns the AppleScript and its quoting and
    real-paths the cwd. argv stays a LIST handed over whole behind `--`, so no
    caller-side quoting is needed. SYNC_SPAWN_SINK is this repo's test fence,
    exported to the kit as SPAWN_SINK. Returns the kit's exit code."""
    kit = _spawn_kit_path()
    if not (kit.is_file() and os.access(kit, os.X_OK)):
        sys.stderr.write("windowdriver: the vendored spawn kit is missing or not executable at %s\n" % kit)
        return 127
    env = {k: v for k, v in os.environ.items() if k not in SESSION_IDENTITY_VARS}
    if env.get("SYNC_SPAWN_SINK"):
        env["SPAWN_SINK"] = env["SYNC_SPAWN_SINK"]
    cmd = [str(kit), "open", "--surface", "auto", "--cwd", str(cwd),
           "--title", "Claude Code", "--"] + shell_argv_list(argv)
    r = subprocess.run(cmd, env=env, capture_output=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0 and r.stdout:
        # the kit prints its FAILED <reason> line on stdout — forward ONLY that first line so
        # a failed launch is never silent and never multi-line noise (ONE-reason surface)
        first = r.stdout.splitlines()[0] if r.stdout.splitlines() else ""
        sys.stderr.write(first + "\n")
    return r.returncode


def _linux_driver(argv, cwd, receipt_dir, launch_id):
    """Linux (Task 8 port): open a real terminal window through the first terminal
    emulator on PATH (all take `-e sh -c <cmd>`), after a GUI-session check
    (DISPLAY or WAYLAND_DISPLAY). No GUI or no emulator -> ONE reason on stderr,
    exit 1 — never a silent no-op, and never the vendored macOS-only spawn kit.
    argv stays a LIST; it is shlex-quoted into the single `sh -c` string."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        sys.stderr.write("windowdriver: window launch on Linux needs a GUI session "
                         "(set DISPLAY or WAYLAND_DISPLAY)\n")
        return 1
    inner = "cd " + shlex.quote(str(cwd)) + " && " + " ".join(shlex.quote(a) for a in argv)
    # never inherit the parent session's identity (same set as the darwin kit path — M2 QC):
    env = {k: v for k, v in os.environ.items() if k not in SESSION_IDENTITY_VARS}
    # per-emulator exec-arg style (gnome-terminal >= 3.8 dropped `-e` for `--`), and an
    # emulator that fails at exec must fall through to the next candidate, not dead-end
    emu = None
    last_err = None
    for cand in LINUX_TERMINAL_EMULATORS:
        emu = _which(cand)
        if not emu:
            continue
        sep = "--" if cand == "gnome-terminal" else "-e"
        try:
            r = subprocess.run([emu, sep, "sh", "-c", inner], cwd=cwd, env=env,
                               capture_output=True)
        except OSError as e:
            last_err = e
            continue
        if r.returncode == 0:
            return 0
        last_err = r.returncode
    if last_err is not None and emu is not None:
        sys.stderr.write("windowdriver: terminal emulator launch failed (last: %s exited %s)\n"
                         % (emu, last_err))
        return 1
    sys.stderr.write("windowdriver: window launch on Linux needs a terminal emulator "
                     "(one of: %s); on macOS this uses osascript\n"
                     % ", ".join(LINUX_TERMINAL_EMULATORS))
    return 1


def _windows_driver(argv, cwd, receipt_dir, launch_id):
    # cmd /c with argv list via subprocess (no shell string interpolation)
    return subprocess.run(["cmd", "/c"] + shell_argv_list(argv), cwd=cwd,
                          capture_output=True).returncode


def launch(argv, cwd, driver=None, platform=None, wait_seconds=30, poll_interval=1.0,
           receipt_parent=None):
    """Launch argv in a real terminal window. driver is injectable for tests;
    default selects by platform. Never relaunches on uncertain acceptance."""
    platform = platform or sys_platform()
    argv = shell_argv_list(argv)
    launch_id = new_launch_id()
    rdir = new_receipt_dir(Path(receipt_parent or tempfile.gettempdir()), launch_id)
    # the target may reference its own receipt dir via this whole-token placeholder
    argv = [a.replace("{receipt_dir}", str(rdir)) for a in argv]
    if driver is None:
        has_launcher = (_which("osascript") is not None) if platform == "darwin" else True
        kind = select_driver(platform, has_launcher)
        driver = {"terminal-app": _terminal_app_driver,
                  "linux-terminal": _linux_driver,
                  "windows-terminal": _windows_driver}.get(kind)
        if driver is None:
            sys.stderr.write("windowdriver: window launch on %s needs macOS (osascript), "
                             "Windows (cmd /c), or Linux (a terminal emulator with "
                             "DISPLAY/WAYLAND_DISPLAY)\n" % platform)
            return LaunchResult("request-error", launch_id, str(rdir))
    rc = driver(argv, str(cwd), str(rdir), launch_id)
    if rc != 0:
        return LaunchResult("request-error", launch_id, str(rdir))
    # bounded wait for the frontend receipt
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        try:
            validate_receipt(rdir, launch_id, max_age=wait_seconds + 60)
            return LaunchResult("frontend-started", launch_id, str(rdir))
        except ReceiptError:
            time.sleep(poll_interval)
    return LaunchResult("not-verified", launch_id, str(rdir), relaunches=0)


def sys_platform():
    import sys
    return sys.platform


def _which(cmd):
    import shutil
    return shutil.which(cmd)
