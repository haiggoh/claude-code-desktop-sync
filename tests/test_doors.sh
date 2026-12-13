#!/bin/sh
# test_doors.sh — every door listed in README "Requirements and floor" must probe WORKS or
# REASON at the base floor (never CRASH, never SILENT). Run: sh tests/test_doors.sh
# The probe classifier (floor-sandbox.sh): WORKS = exit 0 + stdout; REASON = non-zero +
# a stderr line naming the dependency or an install command; SILENT/CRASH fail here.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
fail=0
STEPS=$(mktemp)
T=$(mktemp -d)
trap 'rm -f "$STEPS"; rm -rf "$T"' EXIT
printf 'true\n' > "$STEPS"

probe() { # <name> <cmd>
  name=$1; cmd=$2
  out=$(floor-sandbox.sh macos "$STEPS" --probe "$cmd" 2>/dev/null | tail -1)
  case $out in
    WORKS*|REASON*) printf 'ok   %s: %s\n' "$name" "$out" ;;
    *) printf 'FAIL %s: %s\n' "$name" "$out"; fail=1 ;;
  esac
}

# the hook door (hooks.json SessionStart): base floor -> ONE reason on stdout, exit 0
# (no DOOR_SESSION pin: each probe run is its own session — a pinned key would leave its
# once-per-session marker in /tmp and every later run would read SILENT)
probe hook-door "printf '%s' '{\"session_id\":\"floor-doors\"}' | sh '$ROOT/bin/desktop-sync' --hook '$ROOT/bin/sync_code_desktop.py'"
# the CLI door (README + skills document this route): base floor, no TTY -> ONE reason on stderr
probe cli-door "sh '$ROOT/bin/desktop-sync' --help"
# the engine route the skill uses for profile/project subcommands: same CLI semantics
probe engine-door "sh '$ROOT/bin/desktop-sync' --engine profile"

# Installed-route door: reached through a SYMLINK with a readlink-less PATH, the chase must
# fall back to `ls -l` (joyia-keyswitch 0.5.2 measured the CRASH here). Through the symlink
# the door must print the same REASON as the direct route, never CRASH.
ln -s "$ROOT/bin/desktop-sync" "$T/desktop-sync-link"
probe via-symlink "sh '$T/desktop-sync-link' --help"

# Broken-install guard: a wrapper copy whose ROOT has no lib/door must print ONE reason
# (REASON, `needs door-kit:` — matches floor-sandbox's classifier regex), never the raw
# source crash (CRASH). Planted negative for the kit guard.
mkdir -p "$T/broken"
cp "$ROOT/bin/desktop-sync" "$T/broken/desktop-sync"
probe broken-install "sh '$T/broken/desktop-sync' --help"

# Partial kit: door.sh present but door-uv.sh missing must ALSO hit the guard (the guard
# checks BOTH kit files — a partial install must not reach the raw source crash on
# door-uv.sh; motion-pipeline 0.10.4 lesson). The kit sits at $T/lib/door — the ROOT the
# wrapper at $T/partial/ resolves (its parent) — with door.sh PRESENT and door-uv.sh
# ABSENT, and the probe asserts the DOOR-KIT reason specifically: under a single-file
# guard mutation this copy passes the guard and prints the PYTHON reason, which fails here.
mkdir -p "$T/partial" "$T/lib/door"
cp "$ROOT/bin/desktop-sync" "$T/partial/desktop-sync"
cp "$ROOT/lib/door/door.sh" "$T/lib/door/door.sh"
PARTIAL_OUT=$(floor-sandbox.sh macos "$STEPS" --probe "sh '$T/partial/desktop-sync' --help" 2>/dev/null | tail -1)
case $PARTIAL_OUT in
  REASON*door-kit*) printf 'ok   broken-install-partial: %s\n' "$PARTIAL_OUT" ;;
  *) printf 'FAIL broken-install-partial: expected the door-kit reason, got: %s\n' "$PARTIAL_OUT"; fail=1 ;;
esac

# Bare RELATIVE symlink target: a link in the door's own dir pointing at the real wrapper by
# bare name (`ln -s desktop-sync .t-desktop-sync-link`), invoked by ABSOLUTE path. The chase
# must join the link's directory; the old `*) SELF=$LINK ;;` case dropped it, so ROOT came
# from the caller's CWD and a valid install degraded to the door-kit guard reason. A valid
# install must print the PYTHON reason, not the guard's.
ln -s desktop-sync "$ROOT/bin/.t-desktop-sync-link"
BARE_OUT=$(floor-sandbox.sh macos "$STEPS" --probe "sh '$ROOT/bin/.t-desktop-sync-link' --help" 2>/dev/null | tail -1)
rm -f "$ROOT/bin/.t-desktop-sync-link"
case $BARE_OUT in
  REASON*Python*) printf 'ok   bare-rel-link: %s\n' "$BARE_OUT" ;;
  *) printf 'FAIL bare-rel-link: expected the Python reason, got: %s\n' "$BARE_OUT"; fail=1 ;;
esac

# ---- CLT floor (python 3.9 + bash 3.2 first on PATH, the audit's clt-runner shape) ----
# The audit's OLD-door CLT verdicts were SILENT(3); after the fix the hook door must WORKS
# (with a seeded fixture the engine has a real sync and prints its [claude-sync] line) and
# the CLI door WORKS (real --help through the found python3) or REASON (no CLT on this
# machine — the door excludes Apple's /usr/bin/python3 installer shim by design).
CR="$T/clt-runner.sh"
printf '#!/bin/sh\nexec env -i HOME="$SANDBOX_HOME" PATH="/bin:/usr/bin" STEPS_DIR="$SANDBOX_STEPS_DIR" bash -o pipefail -c "$1"\n' > "$CR"
chmod +x "$CR"

clt_probe() { # <name> <cmd>
  name=$1; cmd=$2
  out=$(floor-sandbox.sh macos "$STEPS" --probe "$cmd" --runner "$CR" 2>/dev/null | tail -1)
  case $out in
    WORKS*|REASON*) printf 'ok   %s: %s\n' "$name" "$out" ;;
    *) printf 'FAIL %s: %s\n' "$name" "$out"; fail=1 ;;
  esac
}

# seed script: runs INSIDE the sandbox (its $HOME is the fresh sandbox home) — writes a
# one-server Code config + empty Desktop config, then runs the hook door for real
SEED="$T/clt-hook-seed.sh"
cat > "$SEED" <<EOF
mkdir -p "\$HOME/.claude" "\$HOME/Library/Application Support/Claude" || exit 3
printf '%s' '{"mcpServers":{"floor-foo":{"command":"/bin/echo","args":["hi"]}}}' > "\$HOME/.claude.json" || exit 3
printf '%s' '{}' > "\$HOME/Library/Application Support/Claude/claude_desktop_config.json" || exit 3
printf '%s' '{"session_id":"floor-doors"}' | sh '$ROOT/bin/desktop-sync' --hook '$ROOT/bin/sync_code_desktop.py'
EOF
clt_probe hook-door-clt-syncs "sh '$SEED'"
clt_probe cli-door-clt "sh '$ROOT/bin/desktop-sync' --help"

rm -f "$STEPS"
if [ "$fail" -eq 0 ]; then
  echo "all doors WORKS/REASON at the base and CLT floors"
fi
exit "$fail"
