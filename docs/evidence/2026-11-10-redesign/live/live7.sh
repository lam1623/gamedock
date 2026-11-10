#!/usr/bin/env bash
# Live check for GameDock #7 on the INSTALLED build: a real dead document-portal FUSE mount, made on
# purpose in a private runtime dir, detected and repaired by the installed CLI.
# The owner's portal is never touched: the probe portal gets its own HOME, XDG_RUNTIME_DIR and D-Bus
# session (so it never shares his Flatpak permission store), and systemctl is a logging shim
# (Slack and Remmina run as Flatpak apps on the real portal, so the real restart is not forced).
set -u
L=/home/lino/.hermes/cache/scratch/gd-live7   # under $HOME: fusermount3's AppArmor profile allows it
GAMEDOCK=/home/lino/.venv/bin/gamedock
rm -rf "$L" 2>/dev/null
mkdir -p -m 700 "$L/xrt" "$L/bin" "$L/data" "$L/home"
cat > "$L/bin/systemctl" <<'EOF'
#!/bin/sh
echo "systemctl $*" >> "${GD_LIVE7_CALLS:?}"
exit 0
EOF
chmod +x "$L/bin/systemctl"
real_state() {
  echo "$(systemctl --user show xdg-document-portal.service -p MainPID -p ActiveEnterTimestamp --value | tr '\n' ' ')$(stat -c %F "/run/user/$(id -u)/doc" 2>&1)"
}
REAL_BEFORE=$(real_state)
echo "real portal before: $REAL_BEFORE"

# 1. probe portal on a private bus, then SIGKILL it together with any fusermount helper
env -i HOME="$L/home" PATH=/usr/bin:/bin XDG_RUNTIME_DIR="$L/xrt" \
  setsid dbus-run-session -- sh -c "/usr/libexec/xdg-document-portal & echo \$! > '$L/portal.pid'; sleep 600" \
  > "$L/portal.log" 2>&1 &
RUNNER=$!
for _ in $(seq 1 60); do mountpoint -q "$L/xrt/doc" && break; sleep 0.1; done
echo "probe mount: $(findmnt -n -o FSTYPE,TARGET "$L/xrt/doc" || echo NONE)"
PORTAL=$(cat "$L/portal.pid" 2>/dev/null)
HELPERS=""
for p in $(ls /proc | grep -E '^[0-9]+$'); do
  [ "$p" = "$$" ] && continue
  exe=$(readlink "/proc/$p/exe" 2>/dev/null)
  case "$exe" in */fusermount3|*/fusermount)
    tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | grep -q -F "$L/xrt/doc" && HELPERS="$HELPERS $p";;
  esac
done
echo "probe portal pid=$PORTAL fusermount helpers=[${HELPERS# }]"
kill -9 $PORTAL $HELPERS 2>/dev/null
sleep 0.5
echo "after SIGKILL, stat: $(stat "$L/xrt/doc" 2>&1 | head -n 1)"

# 2. the installed CLI against that runtime dir; systemctl resolves to the shim
export GD_LIVE7_CALLS="$L/systemctl.calls"
run() {
  env XDG_RUNTIME_DIR="$L/xrt" DBUS_SESSION_BUS_ADDRESS="unix:path=$L/no-bus" PATH="$L/bin:/usr/bin:/bin" \
    GD_LIVE7_CALLS="$GD_LIVE7_CALLS" "$GAMEDOCK" --data-dir "$L/data" "$@"
}
echo "== gamedock check-sandbox (dead mount)"; run check-sandbox; echo "rc=$?"
echo "== gamedock repair-sandbox"; run repair-sandbox; echo "rc=$?"
echo "== gamedock check-sandbox (after repair)"; run check-sandbox; echo "rc=$?"
echo "== systemctl calls seen by the shim"; cat "$GD_LIVE7_CALLS" 2>/dev/null || echo "(none)"
echo "probe mount after: $(findmnt -n -o FSTYPE,TARGET "$L/xrt/doc" || echo 'not mounted'); stat: $(stat -c %F "$L/xrt/doc" 2>&1)"

# 3. the owner's portal and cleanup
REAL_AFTER=$(real_state)
echo "real portal after:  $REAL_AFTER"
[ "$REAL_BEFORE" = "$REAL_AFTER" ] && echo "REAL PORTAL UNTOUCHED" || echo "REAL PORTAL CHANGED"
kill -- "-$RUNNER" 2>/dev/null
sleep 0.3
mountpoint -q "$L/xrt/doc" && fusermount3 -u -z "$L/xrt/doc"
echo "probe processes left: $(pgrep -s "$RUNNER" 2>/dev/null | wc -l)"
