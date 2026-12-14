"""Phase 11-A contract tests: the v2 CLI (bin/desktop-sync) and the mandatory
dependency-free numbered menu + pure menu-spec v1 (get-haiggoh interop at
0227eb5). Rules: subcommands/help/JSON never open the menu; bare no-TTY exits 2
without hanging; blank Enter defaults to read-only preview; confirmation
defaults to No; empty bulk selection is not all; menu-spec validates per the
family contract; effectful actions keep preview/freshness checks in the core.

Run: python3 -m unittest discover -s tests/overhaul -p 'test_*.py'
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
import harness
from core import menu as menu_mod

# POSIX-only CLI-spawning tests skip on Windows (WinError 193 on the POSIX sh door) —
# 2026-12-14 windows-smoke incident; menu-spec validation stays platform-free.
POSIX_ONLY = unittest.skipIf(sys.platform == "win32",
                             "bin/desktop-sync is a POSIX sh door — WinError 193 on Windows")

# POSIX-only kit-path tests skip on Windows (WinError 193 on POSIX sh kits) — see
# test_windowdriver.py for the full 2.2.2 note.
POSIX_ONLY = unittest.skipIf(sys.platform == "win32",
                             "POSIX sh kits cannot exec on Windows (WinError 193)")

REPO = Path(__file__).resolve().parent.parent.parent
ENTRY = REPO / "bin" / "desktop-sync"


def run_cli(args, root, stdin_text=None):
    env = harness.build_env(root)
    # 2.1.1: bin/desktop-sync is the sh door wrapper (lib/door kit) — exec it DIRECTLY
    # (shebang -> sh -> door -> desktop-sync.py), the same seam a user's terminal hits;
    # spawning it under sys.executable would feed python a shell script.
    r = subprocess.run([str(ENTRY)] + args, capture_output=True,
                       input=stdin_text, encoding="utf-8", errors="replace",
                       env={k: v for k, v in env.items()}, cwd=str(root))
    return r


@POSIX_ONLY
class CLITests(unittest.TestCase):
    def test_help_runs_no_menu_no_writes(self):
        with tempfile.TemporaryDirectory() as d:
            before = harness.tree_snapshot(d)
            r = run_cli(["--help"], d)
            self.assertEqual(r.returncode, 0)
            self.assertIn("menu-spec", r.stdout)
            self.assertIn("status", r.stdout)
            self.assertEqual(harness.changed_files(d, before), set())

    def test_unknown_flag_exit_2(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_cli(["--bogus"], d)
            self.assertEqual(r.returncode, 2)

    def test_bare_notty_exits_2_without_hang(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_cli([], d)  # stdin is a pipe, not a TTY
            self.assertEqual(r.returncode, 2)
            self.assertIn("terminal", (r.stderr + r.stdout).lower())

    @unittest.skipUnless(sys.platform != "win32", "pty is POSIX-only; macOS/Linux CI jobs run this")
    def test_bare_tty_menu_is_visible_before_any_input(self):
        # 2.0.1 (user report 2026-11-13): bare `desktop-sync` in Terminal showed NOTHING and
        # looked dead — print_fn was stdout.write (no newline, no flush), so the whole menu sat
        # in the line buffer while readline() blocked; on `q` it dumped as one run-on line. The
        # old menu test passed `lambda t: None` as print_fn, so output was never checked.
        import os
        import pty
        import select
        import time
        with tempfile.TemporaryDirectory() as d:
            before = harness.tree_snapshot(d)
            m, s = pty.openpty()
            p = subprocess.Popen([str(ENTRY)], stdin=s, stdout=s, stderr=s,
                                 env=dict(harness.build_env(d)), cwd=d, start_new_session=True)
            os.close(s)

            def read_for(secs):
                out, end = b"", time.time() + secs
                while time.time() < end:
                    r, _, _ = select.select([m], [], [], 0.1)
                    if r:
                        try:
                            out += os.read(m, 65536)
                        except OSError:
                            break
                    if b"Choose [" in out:
                        break
                return out.decode("utf-8", "replace")

            try:
                shown = read_for(5.0)
                self.assertIsNone(p.poll(), "menu must be waiting for input, not exited")
                spec = menu_mod.build_spec()
                self.assertIn(spec["title"], shown, "title must be visible BEFORE any input")
                lines = [ln.strip() for ln in shown.replace("\r", "").split("\n")]
                for i, a in enumerate(spec["actions"], 1):
                    self.assertIn("%d) %s" % (i, a["label"]), lines,
                                  "each option on its own line, visible before input: %r" % shown[:300])
                self.assertIn("q) Quit", lines)
                os.write(m, b"q\n")
                self.assertEqual(p.wait(timeout=10), 0)
            finally:
                if p.poll() is None:
                    p.kill()
                os.close(m)
            self.assertEqual(harness.changed_files(d, before), set(), "menu + quit writes nothing")

    def test_subcommand_json_agrees_with_human(self):
        with tempfile.TemporaryDirectory() as d:
            rj = run_cli(["status", "--json"], d)
            rh = run_cli(["status"], d)
            self.assertEqual(rj.returncode, 0)
            self.assertEqual(rh.returncode, 0)
            doc = json.loads(rj.stdout)
            self.assertIn("status", doc)
            self.assertIn("status", rh.stdout.lower())

    def test_menu_spec_is_pure_valid_v1(self):
        with tempfile.TemporaryDirectory() as d:
            before = harness.tree_snapshot(d)
            r = run_cli(["menu-spec"], d)
            self.assertEqual(r.returncode, 0)
            spec = json.loads(r.stdout)
            self.assertEqual(spec["menu_spec"], 1)
            self.assertTrue(spec["title"])
            self.assertTrue(spec["actions"])
            self.assertEqual(menu_mod.validate_spec(spec), [], menu_mod.validate_spec(spec))
            self.assertEqual(harness.changed_files(d, before), set(), "menu-spec must be pure")
            labels = [a["label"] for a in spec["actions"]]
            for required in ("Status", "Doctor", "Plan", "Build", "Apply", "Verify",
                             "Recover", "Disable", "Help", "Exit"):
                self.assertTrue(any(required.lower() in lab.lower() for lab in labels),
                                "missing menu action: %s" % required)


class MenuSpecValidatorTests(unittest.TestCase):
    def test_placeholder_without_prompt_rejected(self):
        spec = {"menu_spec": 1, "title": "t", "actions": [
            {"label": "x", "argv": ["tool", "{amount}"], "output": "panel", "prompts": []}]}
        errs = menu_mod.validate_spec(spec)
        self.assertTrue(any("placeholder" in e for e in errs))

    def test_prompt_without_placeholder_rejected(self):
        spec = {"menu_spec": 1, "title": "t", "actions": [
            {"label": "x", "argv": ["tool"], "output": "panel",
             "prompts": [{"id": "a", "question": "q", "type": "text", "default": None, "pattern": None}]}]}
        errs = menu_mod.validate_spec(spec)
        self.assertTrue(any("not referenced" in e for e in errs))

    def test_choice_requires_choices(self):
        spec = {"menu_spec": 1, "title": "t", "actions": [
            {"label": "x", "argv": ["tool", "{c}"], "output": "panel",
             "prompts": [{"id": "c", "question": "q", "type": "choice"}]}]}
        errs = menu_mod.validate_spec(spec)
        self.assertTrue(any("choices" in e for e in errs))

    def test_bad_output_and_version_rejected(self):
        spec = {"menu_spec": 2, "title": "t", "actions": []}
        self.assertTrue(menu_mod.validate_spec(spec))
        spec2 = {"menu_spec": 1, "title": "t", "actions": [
            {"label": "x", "argv": ["tool"], "output": "bogus", "prompts": []}]}
        self.assertTrue(any("output" in e for e in menu_mod.validate_spec(spec2)))

    def test_argv_never_shell_joined(self):
        spec = {"menu_spec": 1, "title": "t", "actions": [
            {"label": "x", "argv": ["tool", "{a}"], "output": "panel",
             "prompts": [{"id": "a", "question": "q", "type": "text", "default": None, "pattern": None}]}]}
        out = menu_mod.build_argv(spec["actions"][0], {"a": "evil; rm -rf ~"})
        self.assertEqual(out, ["tool", "evil; rm -rf ~"],
                         "whole-token substitution keeps the answer ONE argv element")


@POSIX_ONLY
class PlainMenuTests(unittest.TestCase):
    def test_blank_enter_is_preview_not_apply(self):
        with tempfile.TemporaryDirectory() as d:
            before = harness.tree_snapshot(d)
            # feed blank line then quit: must not apply anything
            r = run_cli(["menu", "--plain"], d, stdin_text="\nq\n")
            self.assertIn(r.returncode, (0, 2))
            self.assertEqual(harness.changed_files(d, before), set(),
                             "blank Enter + q must not mutate")

    def test_blank_enter_runs_first_action_only(self):
        spec = menu_mod.build_spec()
        seen = []
        lines = iter(["", "q"])
        def input_fn():
            try:
                return next(lines)
            except StopIteration:
                raise EOFError from None
        ran = menu_mod.run_plain_menu(spec, input_fn, lambda t: None, seen.append)
        self.assertEqual(ran, 1)
        self.assertEqual(seen, [spec["actions"][0]],
                         "blank Enter must run the read-only preview action, nothing else")

    def test_menu_prompts_substitute_placeholders(self):
        # review M2: the menu must ask the spec's prompts; placeholders never
        # pass through literally into an effectful command
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "plug"
            (src / ".claude-plugin").mkdir(parents=True)
            (src / ".claude-plugin" / "plugin.json").write_text('{"name": "plug", "version": "0.1"}')
            (src / "README.md").write_text("# plug\n")
            outdir = Path(d) / "out"
            # choose action 4 (Build… — 1-based menu numbering), then answer its two prompts
            stdin_text = "4\n%s\n%s\nq\n" % (src, outdir)
            r = run_cli(["menu", "--plain"], d, stdin_text=stdin_text)
            self.assertIn(r.returncode, (0, 2))
            self.assertTrue((outdir / "README.md").exists(),
                            "build ran with the ANSWERED paths, not literal {plugin}/{out}")
            self.assertFalse((Path(d) / "{out}").exists(), "no literal-placeholder dir")

    def test_apply_refused_without_host_grant(self):
        # review H3: effectful commands need a verified code-host grant;
        # a sandboxed env (no session markers, no TTY) must be refused
        with tempfile.TemporaryDirectory() as d:
            plan = Path(d) / "p.json"
            plan.write_text(json.dumps({
                "plan_id": "plan-x", "inputs_revision": "r", "status": "ok", "exit_code": 0,
                "actions": [{"action_id": "a1", "kind": "add", "destination": "x.py",
                             "revision": "r", "side_effects": "write",
                             "content_b64": "IyBoZWxsbw==", "base_sha256": None}]}))
            r = run_cli(["apply", "--plan", str(plan), "--yes"], d)
            self.assertEqual(r.returncode, 3, "apply without verified grant -> exit 3")
            self.assertFalse((Path(d) / ".claude" / "x.py").exists())

    def test_unknown_action_rejected_no_apply(self):
        with tempfile.TemporaryDirectory() as d:
            before = harness.tree_snapshot(d)
            r = run_cli(["menu", "--plain"], d, stdin_text="999\nq\n")
            self.assertEqual(harness.changed_files(d, before), set())
            self.assertIn("invalid", (r.stdout + r.stderr).lower())


GET_HAIGGOH_SRC = Path(os.environ.get("GET_HAIGGOH_SRC",
                                      str(Path.home() / "ClaudeWorkspace" / "get-haiggoh")))


@POSIX_ONLY
class GetHaiggohContract(unittest.TestCase):
    """2.0.1: get-haiggoh (docs/menu-spec.md) probes `<argv> --menu-spec` (a FLAG) and opens
    menus with `--return-to get-haiggoh`. 2.0.0 had only the `menu-spec` SUBCOMMAND, so the
    consumer's probe got rc 2 'unknown command' — the producer-side tests never asked the
    consumer."""

    def test_menu_spec_flag_equals_subcommand(self):
        with tempfile.TemporaryDirectory() as d:
            flag, sub = run_cli(["--menu-spec"], d), run_cli(["menu-spec"], d)
            self.assertEqual(flag.returncode, 0, flag.stderr)
            self.assertEqual(json.loads(flag.stdout), json.loads(sub.stdout))

    def test_real_consumer_validator_accepts_our_spec(self):
        # Validate with get-haiggoh's OWN validator, not ours. Skips loudly (reason printed)
        # where no get-haiggoh source exists, e.g. CI; set GET_HAIGGOH_SRC to point at one.
        if not (GET_HAIGGOH_SRC / "get_haiggoh_tui" / "menuspec.py").is_file():
            self.skipTest("get-haiggoh source not found at %s (set GET_HAIGGOH_SRC)" % GET_HAIGGOH_SRC)
        sys.path.insert(0, str(GET_HAIGGOH_SRC))
        try:
            from get_haiggoh_tui import menuspec as consumer
        finally:
            sys.path.remove(str(GET_HAIGGOH_SRC))
        with tempfile.TemporaryDirectory() as d:
            r = run_cli(["--menu-spec"], d)
        self.assertEqual(consumer.validate(json.loads(r.stdout)), [])

    def test_return_to_rejects_unknown_parent(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_cli(["--return-to", "elsewhere"], d).returncode, 2)
            self.assertEqual(run_cli(["--return-to"], d).returncode, 2)

    def test_back_item_is_last_and_runs_nothing(self):
        spec = menu_mod.build_spec()
        shown, ran = [], []
        answers = iter([str(len(spec["actions"]) + 1)])
        n = menu_mod.run_plain_menu(spec, lambda: next(answers), shown.append, ran.append,
                                    back_label=menu_mod.BACK_TO_GET_HAIGGOH)
        self.assertEqual((n, ran), (0, []))
        options = [s for s in shown if s.strip()[:1].isdigit()]
        self.assertTrue(options[-1].endswith(menu_mod.BACK_TO_GET_HAIGGOH), options[-1])

    def test_back_item_absent_when_standalone(self):
        spec = menu_mod.build_spec()
        shown = []
        menu_mod.run_plain_menu(spec, lambda: "q", shown.append, lambda a: None)
        self.assertFalse(any(menu_mod.BACK_TO_GET_HAIGGOH in s for s in shown))


if __name__ == "__main__":
    unittest.main()
