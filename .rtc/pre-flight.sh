#!/usr/bin/env bash
# .rtc/pre-flight.sh — claude-code-desktop-sync's extra ship gates, before anything ships.
#
# Two vendored kits live here and both are checked: lib/door (the hook wrapper, since
# the repo's beginning) and lib/spawn (K9b, plan 2026-12-12-native-surface-spawning —
# core/windowdriver.py opens its darwin window through it). Both are copied from
# run-to-completion by door-kit and NEVER edited here. This gate re-checks the manifest
# checksums AND staleness against the rtc source for each kit
# (`door-kit check --kit <kit> --against "$RTC_ROOT" .`): exit 1 edited/missing,
# 3 stale, 4 the rtc source is unavailable. Inside a release the rtc source MUST
# exist — a missing source is a FAIL, never a skip, because a gate that would cover
# nothing looks identical to a clean gate. RTC_ROOT comes from the env or is
# self-discovered as the run-to-completion checkout next to this repo's canonical
# checkout.
#
# portable/ also carries lib/spawn (core/ resolves the kit next to the repo), so a
# stale portable/ fails here too rather than shipping an install whose kit is missing.
#
# Env: RTC_ROOT — the run-to-completion checkout (optional; self-discovered otherwise)
# Usage: ./.rtc/pre-flight.sh   (run by rtc-ship.sh from the repo root)
# --help must never run the real work: parse args before anything else.
case "${1:-}" in
  -h|--help)
    printf 'Usage: bash %s [--help]\n\n%s\n' "$0" \
      ".rtc/pre-flight.sh — extra ship gates rtc-ship.sh runs before packaging: the vendored-kit gate (door-kit check --kit door|spawn --against \$RTC_ROOT) and the portable/ freshness backstop (build-portable.py --check). Env: RTC_ROOT overrides the run-to-completion checkout."
    exit 0 ;;
  "") ;;
  *) printf 'Usage: bash %s [--help]  (unknown argument: %s)\n' "$0" "$1" >&2; exit 2 ;;
esac

set -uo pipefail

# ---- the vendored kits (lib/door + lib/spawn, K9b) ------------------------------------
_kit_rc=0
for _kit in door spawn; do
  if [ ! -f "lib/$_kit/door-kit.json" ]; then
    echo "✖ lib/$_kit/door-kit.json is missing — re-vendor it with: \$RTC_ROOT/bin/door-kit vendor --kit $_kit ." >&2
    _kit_rc=1
    continue
  fi
done
RTC_ROOT="${RTC_ROOT:-}"
if [ -z "$RTC_ROOT" ]; then
  _common="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
  if [ -n "$_common" ] && [ "$(basename "$_common")" = ".git" ]; then
    RTC_ROOT="$(dirname "$(dirname "$_common")")/run-to-completion"
  fi
fi
if [ -z "$RTC_ROOT" ] || [ ! -x "$RTC_ROOT/bin/door-kit" ]; then
  echo "✖ vendored kits present but the run-to-completion source is unavailable (RTC_ROOT=${RTC_ROOT:-<unresolved>}, no bin/door-kit) — FAIL (release gate; set RTC_ROOT to the run-to-completion checkout)" >&2
  exit 1
fi
for _kit in door spawn; do
  [ -f "lib/$_kit/door-kit.json" ] || continue
  # NB: never `if ! cmd; then _rc=$?` — ! inverts the status, so $? is 0 there; capture with ||
  "$RTC_ROOT/bin/door-kit" check --kit "$_kit" --against "$RTC_ROOT" . || _kit_rc=$?
  if [ "$_kit_rc" != 0 ]; then
    echo "✖ door-kit check FAILED for lib/$_kit (rc=$_kit_rc): the vendored kit was hand-edited, is stale vs $RTC_ROOT, or the rtc source is unavailable (exit 4) — re-vendor with: $RTC_ROOT/bin/door-kit vendor --kit $_kit ." >&2
  fi
done
[ "$_kit_rc" = 0 ] || exit "$_kit_rc"
echo "✓ door-kit check: lib/door + lib/spawn clean and current vs $RTC_ROOT"

# ---- portable/ freshness (it now carries lib/spawn) ----------------------------------
if ! python3 scripts/build-portable.py --check >/dev/null 2>&1; then
  echo '✖ portable/ is stale — run: python3 scripts/build-portable.py (then commit portable/)' >&2
  exit 1
fi
echo "✓ portable/ is a fresh build (lib/spawn included)"
exit 0