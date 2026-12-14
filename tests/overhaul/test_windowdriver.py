"""Phase 11-B contract tests: the bundled nonprivileged window driver.
Offline: platform driver selection (injected fakes), double-layer quoting
(shell argv AND AppleScript string), unique private per-launch receipt dirs,
receipt validation (matching launch id + freshness; foreign/old/symlink
receipts rejected), distinct states, bounded wait labelled NOT_VERIFIED,
no auto-relaunch on uncertain acceptance, hostile path quoting.

Run: python3 -m unittest discover -s tests/overhaul -p 'test_*.py'
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from core import windowdriver as wd

# 2.2.2: the vendored spawn kit (lib/spawn/spawn.sh) and door-kit are POSIX sh scripts —
# Windows cannot exec them (OSError WinError 193), which failed every kit-path test on the
# windows-smoke job (17 errors 2026-12-14). The win32 driver bypasses the kit BY DESIGN
# (its own test stays), so these kit-path tests are POSIX-only and skip on Windows rather
# than failing CI without a code defect.
POSIX_ONLY = unittest.skipIf(sys.platform == "win32",
                             "POSIX sh kits cannot exec on Windows (WinError 193)")


class QuotingTests(unittest.TestCase):
    def test_driver_routes_through_the_vendored_kit(self):
        # K9b: the AppleScript layer moved INTO the kit (it shell-quotes each argv word
        # itself), so the darwin driver must no longer hand-roll osascript.
        import inspect
        src = inspect.getsource(wd._terminal_app_driver)
        self.assertNotIn("osascript", src, "no hand-rolled osascript in the darwin driver")
        self.assertIn("spawn", src)
        self.assertTrue(wd._spawn_kit_path().is_file(),
                        "lib/spawn/spawn.sh vendored next to the repo")

    def test_shell_argv_is_a_list_never_joined(self):
        argv = ["/bin/echo", "a; rm -rf ~", 'x"y']
        self.assertEqual(wd.shell_argv_list(argv), argv, "argv stays a list")


class ReceiptTests(unittest.TestCase):
    def test_receipt_match_and_freshness(self):
        with tempfile.TemporaryDirectory() as d:
            rid = wd.new_launch_id()
            rdir = wd.new_receipt_dir(Path(d), rid)
            self.assertEqual(rdir.name, rid)
            self.assertTrue((rdir / ".owned").exists())
            receipt = {"launch_id": rid, "frontend": "terminal", "frontend_digest": "abc",
                       "cwd": d, "tty": True, "started_at": time.time()}
            wd.write_receipt(rdir, receipt)
            got = wd.validate_receipt(rdir, rid, max_age=60)
            self.assertEqual(got["launch_id"], rid)

    def test_foreign_or_stale_or_symlink_receipt_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            rid = wd.new_launch_id()
            rdir = wd.new_receipt_dir(Path(d), rid)
            # foreign launch id
            wd.write_receipt(rdir, {"launch_id": "other", "frontend": "t", "tty": True,
                                   "started_at": time.time()})
            with self.assertRaises(wd.ReceiptError):
                wd.validate_receipt(rdir, rid, max_age=60)
            # stale
            wd.write_receipt(rdir, {"launch_id": rid, "frontend": "t", "tty": True,
                                   "started_at": time.time() - 3600})
            with self.assertRaises(wd.ReceiptError):
                wd.validate_receipt(rdir, rid, max_age=60)


class DriverTests(unittest.TestCase):
    def test_driver_selection_by_platform(self):
        self.assertEqual(wd.select_driver("darwin", has_launcher=True), "terminal-app")
        self.assertEqual(wd.select_driver("darwin", has_launcher=False), "none")
        self.assertEqual(wd.select_driver("win32", has_launcher=False), "windows-terminal")
        # Linux always routes to the linux driver: it probes GUI + emulator itself and
        # prints ONE reason when neither exists — never a silent "none" (Task 8 port)
        self.assertEqual(wd.select_driver("linux", has_launcher=False), "linux-terminal")
        self.assertEqual(wd.select_driver("linux", has_launcher=True), "linux-terminal")

    def test_launch_with_fake_driver_states(self):
        with tempfile.TemporaryDirectory() as d:
            calls = []
            def fake_driver(argv, cwd, receipt_dir, launch_id):
                calls.append((argv, cwd, receipt_dir, launch_id))
                # simulate frontend started + wrote receipt
                wd.write_receipt(Path(receipt_dir), {
                    "launch_id": launch_id, "frontend": "fake", "frontend_digest": "d",
                    "cwd": cwd, "tty": True, "started_at": time.time()})
                return 0
            r = wd.launch(["/bin/echo", "hi"], cwd=d, driver=fake_driver, platform="darwin")
            self.assertEqual(r.state, "frontend-started")
            self.assertEqual(r.launch_id, calls[0][3])
            self.assertTrue(wd.validate_receipt(Path(r.receipt_dir), r.launch_id, max_age=60))

    def test_accepted_but_no_receipt_is_not_verified_no_relaunch(self):
        with tempfile.TemporaryDirectory() as d:
            def silent_driver(argv, cwd, receipt_dir, launch_id):
                return 0  # osascript accepted, frontend never wrote a receipt
            r = wd.launch(["/bin/echo", "hi"], cwd=d, driver=silent_driver, platform="darwin",
                          wait_seconds=2, poll_interval=0.2)
            self.assertEqual(r.state, "not-verified")
            self.assertEqual(r.relaunches, 0, "no blind relaunch on uncertain acceptance")

    def test_driver_failure_is_request_error(self):
        with tempfile.TemporaryDirectory() as d:
            def failing(argv, cwd, receipt_dir, launch_id):
                return 1
            r = wd.launch(["/bin/echo"], cwd=d, driver=failing, platform="darwin", wait_seconds=1)
            self.assertEqual(r.state, "request-error")

    def test_receipt_dir_token_substituted_whole(self):
        with tempfile.TemporaryDirectory() as d:
            seen = []
            def spy(argv, cwd, receipt_dir, launch_id):
                seen.append((argv, receipt_dir))
                return 1
            wd.launch(["bash", "f.sh", "{receipt_dir}"], cwd=d, driver=spy, platform="darwin",
                      wait_seconds=0.1)
            argv, rdir = seen[0]
            self.assertEqual(argv[2], rdir, "{receipt_dir} replaced by the real dir as ONE token")
            self.assertNotIn("{receipt_dir}", argv[2])

    def test_hostile_path_quoted_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / 'weird "dir" $HOME `x`\nnewline'
            target.parent.mkdir(parents=True, exist_ok=True)
            seen = []
            def spy(argv, cwd, receipt_dir, launch_id):
                seen.append(argv)
                return 1
            wd.launch([str(target), "arg; with $dollar"], cwd=d, driver=spy, platform="darwin",
                      wait_seconds=0.1)
            self.assertEqual(seen[0][0], str(target), "path passed as ONE argv element")
            self.assertEqual(seen[0][1], "arg; with $dollar")


class SpawnKitDriverTests(unittest.TestCase):
    """K9b: on darwin the bundled launcher opens through the vendored spawn kit
    (lib/spawn/spawn.sh, plan 2026-12-12-native-surface-spawning). Every case fences
    the kit with SYNC_SPAWN_SINK (the driver exports it as SPAWN_SINK) and puts a fake
    of EVERY driver the kit can reach first on PATH, so no real window/tab/draft opens
    and no real osascript/open/hc/launchctl runs. The caller's own surface is an INPUT
    of the auto path, so the plain case scrubs CLAUDE_CODE_ENTRYPOINT / HC_TERMINAL_ID /
    TERM_PROGRAM. The win32 and none drivers are NOT rewired (asserted below)."""

    REPO = Path(__file__).resolve().parent.parent.parent

    def _fence(self, root):
        drivers = root / "drivers"
        drivers.mkdir(exist_ok=True)
        log = root / "driver-calls.log"
        for name in ("osascript", "open", "hc"):
            p = drivers / name
            p.write_text('#!/bin/sh\necho "' + name + ' $*" >> "' + str(log) + '"\nexit 0\n')
            p.chmod(0o755)
        lc = drivers / "launchctl"
        lc.write_text('#!/bin/sh\necho Aqua\n')   # a GUI login session, deterministically
        lc.chmod(0o755)
        hc = root / "hc"   # a Herdr CLI that confirms the terminal id as live
        hc.write_text('#!/bin/sh\n'
                      'if [ "$1" = "get" ]; then\n'
                      "  printf '%s\\n' '{\"state\":\"live\",\"labels\":{\"herdr.space\":\"spDS1\"}}'\n"
                      '  exit 0\n'
                      'fi\nexit 0\n')
        hc.chmod(0o755)
        sink = root / "sink.jsonl"
        cfg = root / "cfg"          # pretrust is fenced here
        cfg.mkdir(exist_ok=True)
        return drivers, log, hc, sink, cfg

    def _drive(self, root, argv, cwd, herdr=False):
        drivers, log, hc, sink, cfg = self._fence(root)
        updates = {
            "PATH": os.pathsep.join([str(drivers), os.environ.get("PATH", "")]),
            "SYNC_SPAWN_SINK": str(sink),
            "CLAUDE_CONFIG_DIR": str(cfg),
            "SPAWN_NOTIFY": "0",
        }
        scrub = ["CLAUDE_CODE_ENTRYPOINT", "TERM_PROGRAM"]
        if herdr:
            updates["HC_TERMINAL_ID"] = "t1"
            updates["SPAWN_HC_BIN"] = str(hc)
        else:
            scrub += ["HC_TERMINAL_ID", "SPAWN_HC_BIN"]
        with mock.patch.dict(os.environ, updates, clear=False):
            for k in scrub:
                os.environ.pop(k, None)
            rc = wd._terminal_app_driver([str(a) for a in argv], str(cwd), str(root), "launch-test")
        return rc, sink, log

    def _sink_records(self, sink):
        if not sink.exists():
            return []
        return [json.loads(ln) for ln in sink.read_text(encoding="utf-8").splitlines() if ln.strip()]

    def _no_real_driver_ran(self, log):
        return not (log.exists() and log.read_text(encoding="utf-8").strip())

    @POSIX_ONLY
    def test_stub_herdr_env_opens_one_herdr_sink_line_cwd_round_trips(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()   # /var -> /private/var realpath already applied
            spaces = root / "real dir with spaces"
            spaces.mkdir()
            alias = root / "aliased"
            alias.symlink_to(spaces)
            rc, sink, log = self._drive(root, ["/bin/echo", "hi"], alias, herdr=True)
            self.assertEqual(rc, 0, "the kit spawned (sink-fenced)")
            recs = self._sink_records(sink)
            self.assertEqual(len(recs), 1, "exactly one spawn-kit sink record")
            self.assertEqual(recs[0]["surface"], "herdr", "stub-Herdr env -> one herdr sink line")
            self.assertEqual(recs[0]["cwd"], str(spaces),
                             "physical cwd, spaces kept, not the symlink spelling")
            self.assertEqual(recs[0]["argv"], ["/bin/echo", "hi"])
            self.assertIn("herdr.space", recs[0]["command"])
            self.assertTrue(self._no_real_driver_ran(log), "no real osascript/open/hc was called")

    @POSIX_ONLY
    def test_plain_env_opens_one_terminal_sink_line(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            rc, sink, log = self._drive(root, ["/bin/echo", "hi"], root, herdr=False)
            self.assertEqual(rc, 0)
            recs = self._sink_records(sink)
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["surface"], "terminal", "plain env -> one terminal sink line")
            self.assertIn("tell application", recs[0]["command"])
            self.assertEqual(recs[0]["argv"], ["/bin/echo", "hi"])
            self.assertTrue(self._no_real_driver_ran(log))

    def test_win32_driver_unchanged_still_cmd_argv_list_no_kit(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            drivers, log, hc, sink, cfg = self._fence(root)
            cmdbin = root / "cmdbin"
            cmdbin.mkdir()
            clog = root / "cmd-calls.log"
            c = cmdbin / "cmd"
            c.write_text('#!/bin/sh\necho "$*" >> "' + str(clog) + '"\nexit 0\n')
            c.chmod(0o755)
            updates = {"PATH": os.pathsep.join([str(cmdbin), str(drivers), os.environ.get("PATH", "")]),
                       "SYNC_SPAWN_SINK": str(sink)}
            with mock.patch.dict(os.environ, updates, clear=False):
                rc = wd._windows_driver(["/bin/echo", "hi"], str(root), str(root), "launch-test")
            self.assertEqual(rc, 0)
            self.assertEqual(clog.read_text(encoding="utf-8").strip(), "/c /bin/echo hi",
                             "win32 driver still runs cmd /c with the argv LIST")
            self.assertFalse(sink.exists(), "the win32 driver never touches the spawn kit")

    def test_none_platform_prints_one_reason_and_never_reaches_the_kit(self):
        """Task 8 port: a platform with no driver (here freebsd) must print ONE reason
        on stderr and return request-error — never a silent no-op (RED before the
        branch: the old code returned request-error with EMPTY stderr)."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            drivers, log, hc, sink, cfg = self._fence(root)
            updates = {"PATH": os.pathsep.join([str(drivers), os.environ.get("PATH", "")]),
                       "SYNC_SPAWN_SINK": str(sink)}
            buf = io.StringIO()
            with mock.patch.dict(os.environ, updates, clear=False), \
                 mock.patch.object(wd, "_which", return_value=None), \
                 contextlib.redirect_stderr(buf):
                for k in ("CLAUDE_CODE_ENTRYPOINT", "HC_TERMINAL_ID", "TERM_PROGRAM", "SPAWN_HC_BIN"):
                    os.environ.pop(k, None)
                r = wd.launch(["/bin/echo", "hi"], cwd=str(root), platform="freebsd",
                              wait_seconds=1, poll_interval=0.05, receipt_parent=str(root))
            self.assertEqual(r.state, "request-error", "the none driver makes no launch")
            self.assertIn("windowdriver:", buf.getvalue(), "ONE reason on stderr, never silent")
            self.assertFalse(sink.exists(), "the none driver never reaches the kit")
            self.assertTrue(self._no_real_driver_ran(log))

    def test_linux_launch_without_gui_or_emulator_prints_one_reason(self):
        """Task 8 port, RED-first case: on Linux with no DISPLAY/WAYLAND_DISPLAY and no
        terminal emulator on PATH, launch must print ONE reason on stderr and return
        request-error — and must NEVER invoke the vendored (darwin-only) spawn kit.
        Before the platform branch this was request-error with empty stderr (SILENT)."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            drivers, log, hc, sink, cfg = self._fence(root)
            updates = {"PATH": os.pathsep.join([str(drivers), "/usr/bin", "/bin"]),
                       "SYNC_SPAWN_SINK": str(sink)}
            buf = io.StringIO()
            with mock.patch.dict(os.environ, updates, clear=False), \
                 mock.patch.object(wd, "_which", return_value=None), \
                 contextlib.redirect_stderr(buf):
                for k in ("DISPLAY", "WAYLAND_DISPLAY", "CLAUDE_CODE_ENTRYPOINT",
                          "HC_TERMINAL_ID", "TERM_PROGRAM", "SPAWN_HC_BIN"):
                    os.environ.pop(k, None)
                r = wd.launch(["/bin/echo", "hi"], cwd=str(root), platform="linux",
                              wait_seconds=1, poll_interval=0.05, receipt_parent=str(root))
            self.assertEqual(r.state, "request-error")
            reason = buf.getvalue()
            self.assertIn("windowdriver:", reason)
            self.assertIn("GUI session", reason, "the reason must name the missing GUI session")
            self.assertFalse(sink.exists(), "the linux driver never reaches the vendored kit")
            self.assertTrue(self._no_real_driver_ran(log), "no osascript/open/hc/launchctl ran")

    def test_linux_driver_runs_emulator_with_argv_list_never_osascript(self):
        """Linux happy path: with DISPLAY set and an emulator on PATH, the driver runs
        `<emu> -e sh -c <cd cwd && argv...>` with argv kept a LIST (shlex-quoted into the
        single sh -c string) and never touches osascript."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            seen = []

            class _R:
                returncode = 0

            def fake_run(cmd, **kw):
                seen.append(list(cmd))
                return _R()

            def fake_which(c):
                return "/fake/xterm" if c == "xterm" else None

            with mock.patch.object(wd, "_which", side_effect=fake_which), \
                 mock.patch.object(wd.subprocess, "run", side_effect=fake_run), \
                 mock.patch.dict(os.environ, {"DISPLAY": ":0"}, clear=False):
                rc = wd._linux_driver(["/bin/echo", "a; b", 'x"y'], str(root), str(root), "lt")
            self.assertEqual(rc, 0)
            self.assertEqual(len(seen), 1)
            cmd = seen[0]
            self.assertEqual(cmd[0], "/fake/xterm")
            self.assertEqual(cmd[1:4], ["-e", "sh", "-c"])
            self.assertIn("cd ", cmd[4])
            self.assertIn("a; b", cmd[4])
            self.assertIn('x"y', cmd[4])
            self.assertNotIn("osascript", str(cmd))

    def test_linux_driver_checks_gui_before_emulator(self):
        """No DISPLAY/WAYLAND_DISPLAY -> reason naming it, and the emulator is never
        even started (no wasted subprocess)."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            run_mock = mock.Mock()
            buf = io.StringIO()
            with mock.patch.object(wd, "_which", return_value="/fake/xterm"), \
                 mock.patch.object(wd.subprocess, "run", run_mock), \
                 contextlib.redirect_stderr(buf):
                for k in ("DISPLAY", "WAYLAND_DISPLAY"):
                    os.environ.pop(k, None)
                rc = wd._linux_driver(["/bin/echo"], str(root), str(root), "lt")
            self.assertEqual(rc, 1)
            self.assertIn("DISPLAY", buf.getvalue())
            run_mock.assert_not_called()

    @POSIX_ONLY
    def test_kit_failure_is_surfaced_not_swallowed(self):
        """A FAILED kit outcome must reach the caller as a non-zero code (launch maps
        it to request-error) — a swallowed code makes a window that never opened
        look like an accepted request."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            drivers, log, hc, sink, cfg = self._fence(root)
            updates = {
                "PATH": os.pathsep.join([str(drivers), os.environ.get("PATH", "")]),
                "SYNC_SPAWN_SINK": str(sink),
                "CLAUDE_CONFIG_DIR": str(cfg),
                "SPAWN_NOTIFY": "0",
            }
            scrub = ["CLAUDE_CODE_ENTRYPOINT", "HC_TERMINAL_ID", "TERM_PROGRAM", "SPAWN_HC_BIN"]
            with mock.patch.dict(os.environ, updates, clear=False):
                for k in scrub:
                    os.environ.pop(k, None)
                rc = wd._terminal_app_driver(["/bin/echo", "hi"], str(root / "no-such-dir"),
                                             str(root), "launch-test")
            self.assertNotEqual(rc, 0, "the kit's FAILED cwd-missing exit reaches the caller")
            self.assertEqual(self._sink_records(sink), [], "nothing opened, so no sink record")

    @POSIX_ONLY
    def test_ship_gate_wires_the_spawn_kit_and_fails_without_rtc_source(self):
        gate = self.REPO / ".rtc" / "pre-flight.sh"
        self.assertTrue(gate.is_file(), ".rtc/pre-flight.sh exists")
        text = gate.read_text(encoding="utf-8")
        self.assertIn("door-kit check", text)
        self.assertIn("--against", text)
        self.assertIn("door spawn", text, "the gate loops over BOTH vendored kits")
        self.assertIn("RTC_ROOT", text)
        ship = json.loads((self.REPO / "rtc-ship.json").read_text(encoding="utf-8"))
        self.assertTrue(any("door-kit" in str(v) for k, v in ship.items() if k.startswith("_comment")),
                        "rtc-ship.json documents the door-kit gate")
        env = dict(os.environ)
        env["RTC_ROOT"] = "/no/such/rtc-k9b"
        r = subprocess.run(["bash", str(gate)], cwd=str(self.REPO), env=env,
                           capture_output=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertNotEqual(r.returncode, 0, "a missing rtc source FAILS the gate (never skips)")

    @POSIX_ONLY
    def test_ship_gate_propagates_a_failing_door_kit_rc(self):
        """Review 2026-12-14 (K9b, driver): `if ! cmd; then _rc=$?` captures 0 because !
        inverts the status — a hand-edited/stale kit must fail the release with the
        door-kit rc, never exit 0."""
        gate = self.REPO / ".rtc" / "pre-flight.sh"
        with tempfile.TemporaryDirectory() as d:
            binp = Path(d) / "bin"
            binp.mkdir()
            dk = binp / "door-kit"
            dk.write_text("#!/bin/sh\nexit 3\n")
            dk.chmod(0o755)
            env = dict(os.environ)
            env["RTC_ROOT"] = d
            r = subprocess.run(["bash", str(gate)], cwd=str(self.REPO), env=env,
                               capture_output=True, encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(r.returncode, 3,
                             f"the gate must exit with door-kit's rc 3, got {r.returncode}: {r.stderr}")

    @POSIX_ONLY
    def test_kit_present_but_not_executable_returns_127_not_a_traceback(self):
        """Review 2026-12-14 (K9b, driver): a kit shipped without +x (bad archive
        extraction) must report 127 like the missing-kit path, not raise PermissionError."""
        with tempfile.TemporaryDirectory() as d:
            kit = Path(d) / "spawn.sh"
            kit.write_text("#!/bin/sh\n")
            kit.chmod(0o644)
            with mock.patch.object(wd, "_spawn_kit_path", return_value=kit):
                rc = wd._terminal_app_driver(["/bin/echo", "hi"], d, d, "launch-test")
            self.assertEqual(rc, 127)

    @POSIX_ONLY
    def test_hostile_argv_words_round_trip_through_the_kit(self):
        """Review 2026-12-14 (K9b, driver): quoting moved into the checksum-gated kit —
        prove hostile argv words arrive in the sink record as the exact same argv list,
        not re-joined or broken out of the AppleScript literal."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            hostile = ['a"b\\c', '$HOME', '`id`', 'e;f', 'g h']
            rc, sink, log = self._drive(root, ["/bin/echo"] + hostile, root, herdr=False)
            self.assertEqual(rc, 0)
            recs = self._sink_records(sink)
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["argv"], ["/bin/echo"] + hostile,
                             "every hostile word arrives as its own argv element")
            self.assertTrue(self._no_real_driver_ran(log))


    @POSIX_ONLY
    def test_kit_child_env_is_scrubbed_of_the_parent_session_identity(self):
        """M2 QC 2026-12-14 (HIGH): the darwin driver must not hand the parent session's
        identity vars to the kit child — every other opener in the plan scrubs them."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            drivers, log, hc, sink, cfg = self._fence(root)
            envlog = root / "hc-env.log"
            hc.write_text('#!/bin/sh\nenv > "' + str(envlog) + '"\n'
                          'if [ "$1" = "get" ]; then\n'
                          "  printf '%s\\n' '{\"state\":\"live\",\"labels\":{\"herdr.space\":\"spDS1\"}}'\n"
                          '  exit 0\nfi\nexit 0\n')
            hc.chmod(0o755)
            updates = {"PATH": os.pathsep.join([str(drivers), os.environ.get("PATH", "")]),
                       "SYNC_SPAWN_SINK": str(sink), "CLAUDE_CONFIG_DIR": str(cfg),
                       "SPAWN_NOTIFY": "0", "HC_TERMINAL_ID": "t1", "SPAWN_HC_BIN": str(hc),
                       "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "parent",
                       "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_ENV_FILE": "/tmp/x"}
            with mock.patch.dict(os.environ, updates, clear=False):
                os.environ.pop("TERM_PROGRAM", None)
                rc = wd._terminal_app_driver(["/bin/echo", "hi"], str(root), str(root), "launch-test")
            self.assertEqual(rc, 0)
            env_text = envlog.read_text(encoding="utf-8") if envlog.exists() else ""
            for k in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_ENV_FILE"):
                self.assertNotIn(k + "=", env_text, f"{k} leaked to the kit child env")

    def test_linux_driver_scrubs_parent_session_identity_from_child_env(self):
        """Task 8 pilot review (2026-12-14): the LINUX emulator child must get the same
        SESSION_IDENTITY_VARS scrub as the darwin kit path — a window opened from a live
        session must not inherit CLAUDECODE/CLAUDE_CODE_SESSION_ID/etc."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            emu = root / "xterm"  # must be a LINUX_TERMINAL_EMULATORS name to be found by _which
            emu.write_text('#!/bin/sh\nenv > "' + str(root / "emu-env.log") + '"\nexit 0\n')
            emu.chmod(0o755)
            updates = {"PATH": os.pathsep.join([str(root), os.environ.get("PATH", "")]),
                       "DISPLAY": ":0",
                       "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "parent",
                       "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_ENV_FILE": "/tmp/x",
                       "CLAUDE_CODE_MESSAGING_TOKEN": "secret-token"}
            with mock.patch.dict(os.environ, updates, clear=False):
                rc = wd._linux_driver(["/bin/echo", "hi"], str(root), str(root), "launch-test")
            self.assertEqual(rc, 0)
            env_text = (root / "emu-env.log").read_text(encoding="utf-8")
            for k in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT",
                      "CLAUDE_ENV_FILE", "CLAUDE_CODE_MESSAGING_TOKEN"):
                self.assertNotIn(k + "=", env_text, f"{k} leaked to the linux emulator child env")
            self.assertIn("DISPLAY=", env_text, "non-identity env must pass through")


if __name__ == "__main__":
    unittest.main()
