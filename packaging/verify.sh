#!/usr/bin/env bash
# Install a GameDock package on this distribution and check that the installed app works.
#
# Run as root in a disposable container of the target distribution:
#   packaging/verify.sh <gamedock .deb | .rpm | .pkg.tar.zst>
# 1. installs it with the distribution's own package manager, so its declared dependencies resolve;
# 2. fails when a Qt part the app loads cannot resolve a system library (ldd);
# 3. as an ordinary user: runs the CLI, packaging/smoke.py (Qt imports, libarchive, bwrap) and opens
#    the real window on an X server (Xvfb, the xcb platform, not offscreen);
# 4. removes the package and fails when it leaves files behind in /opt/gamedock.
set -euo pipefail

package=$(realpath "${1:?usage: packaging/verify.sh <package file>}")
here=$(cd "$(dirname "$0")" && pwd)
[ "$(id -u)" = 0 ] || { echo "verify.sh: run as root in a disposable container" >&2; exit 1; }
# shellcheck source=/dev/null
. /etc/os-release
echo "== $PRETTY_NAME: $(basename "$package")"

# -- 1. install ------------------------------------------------------------------------------------
# The test tools (Xvfb, xwininfo, useradd, awk) are installed beside it; the app never needs them.
case "$package" in
    *.deb)
        export DEBIAN_FRONTEND=noninteractive
        apt-get update -qq
        apt-get install -y -qq --no-install-recommends "$package" xvfb x11-utils passwd >/dev/null
        remove() { apt-get purge -y -qq gamedock >/dev/null; }
        ;;
    *.rpm)
        if command -v dnf >/dev/null; then
            dnf install -y -q "$package" xorg-x11-server-Xvfb /usr/bin/xwininfo shadow-utils
            remove() { dnf remove -y -q gamedock; }
        else
            zypper --non-interactive --quiet refresh
            zypper --non-interactive --quiet install --allow-unsigned-rpm "$package" \
                xorg-x11-server-Xvfb xwininfo shadow gawk
            remove() { zypper --non-interactive --quiet remove gamedock; }
        fi
        ;;
    *.pkg.tar.zst)
        pacman -Syu --noconfirm --noprogressbar >/dev/null
        pacman -U --noconfirm --noprogressbar "$package" >/dev/null
        pacman -S --noconfirm --needed --noprogressbar xorg-server-xvfb xorg-xwininfo >/dev/null
        remove() { pacman -R --noconfirm --noprogressbar gamedock >/dev/null; }
        ;;
    *) echo "verify.sh: unknown package type: $package" >&2; exit 1 ;;
esac
for path in /usr/bin/gamedock /opt/gamedock/python/bin/python3 /usr/share/applications/gamedock.desktop \
            /usr/share/icons/hicolor/scalable/apps/gamedock.svg; do
    [ -e "$path" ] || { echo "verify.sh: missing after install: $path" >&2; exit 1; }
done

# -- 2. every Qt part the app loads resolves its system libraries ----------------------------------
qt=$(echo /opt/gamedock/python/lib/python3.*/site-packages/PySide6)
missing=$(
    cd "$qt"  # the plugin globs below expand inside the bundle
    for part in Qt/lib/libQt6{Core,Gui,Widgets,Svg,DBus,XcbQpa,OpenGL}.so.6 \
                Qt{Core,Gui,Widgets,Svg}.abi3.so Qt/plugins/platforms/libq{xcb,offscreen}.so \
                Qt/plugins/xcbglintegrations/*.so Qt/plugins/iconengines/libqsvgicon.so \
                Qt/plugins/imageformats/libq{svg,jpeg,gif,ico}.so; do
        [ -e "$qt/$part" ] || { echo "absent: $part"; continue; }
        ldd "$qt/$part" | awk -v part="$part" '/not found/ {print part ": " $1}'
    done
)
[ -z "$missing" ] || { printf 'verify.sh: unresolved libraries:\n%s\n' "$missing" >&2; exit 1; }
echo "ldd: every loaded Qt part resolves"

# -- 3. the installed app, as an ordinary user -------------------------------------------------------
useradd --create-home --user-group gdprobe
home=/home/gdprobe
install -o gdprobe -g gdprobe -m 0644 "$here/smoke.py" "$home/smoke.py"
install -o gdprobe -g gdprobe -m 0700 -d "$home/runtime"
user_env=(env -i HOME="$home" USER=gdprobe PATH=/usr/bin:/bin LANG=C.UTF-8
          XDG_RUNTIME_DIR="$home/runtime" DISPLAY=:99)
runuser -u gdprobe -- "${user_env[@]}" gamedock --version
runuser -u gdprobe -- "${user_env[@]}" gamedock --data-dir "$home/data" list
runuser -u gdprobe -- "${user_env[@]}" /opt/gamedock/python/bin/python3 -I "$home/smoke.py"

Xvfb :99 -screen 0 1600x1000x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &
xvfb=$!
for _ in $(seq 50); do [ -e /tmp/.X11-unix/X99 ] && break; sleep 0.1; done
# Its own session, so the whole process group (the app and any helper it starts) is stopped at the end.
setsid runuser -u gdprobe -- "${user_env[@]}" QT_QPA_PLATFORM=xcb \
    gamedock --data-dir "$home/data" gui >/tmp/gui.log 2>&1 &
gui=$!
window=""
for _ in $(seq 60); do
    kill -0 "$gui" 2>/dev/null || break
    # The main window: titled "GameDock" with WM_CLASS ("gamedock" "GameDock"), and viewable. Qt's
    # client leader window shares the title but has no class and stays unmapped.
    id=$(DISPLAY=:99 xwininfo -root -tree 2>/dev/null \
        | awk '$2 == "\"GameDock\":" && $3 == "(\"gamedock\"" {print $1; exit}')
    info=$([ -n "$id" ] && DISPLAY=:99 xwininfo -id "$id" 2>/dev/null || true)
    if grep -q 'Map State: IsViewable' <<<"$info"; then
        window=$(awk '/Width:|Height:/ {printf "%s ", $2}' <<<"$info")
        break
    fi
    sleep 1
done
alive=no
kill -0 "$gui" 2>/dev/null && alive=yes
kill -TERM -- "-$gui" 2>/dev/null || true
wait "$gui" 2>/dev/null || true
kill "$xvfb" 2>/dev/null || true
if [ -z "$window" ] || [ "$alive" != yes ]; then
    echo "verify.sh: the GameDock window did not open (alive=$alive); app log:" >&2
    cat /tmp/gui.log >&2
    exit 1
fi
echo "gui: GameDock window mapped on Xvfb, ${window% }(width height)"

# -- 4. removal leaves nothing behind ------------------------------------------------------------------
remove
if [ -e /opt/gamedock ] || [ -e /usr/bin/gamedock ]; then
    echo "verify.sh: files left after removal:" >&2
    find /opt/gamedock /usr/bin/gamedock 2>/dev/null | head -20 >&2
    exit 1
fi
echo "== $PRETTY_NAME: OK"
