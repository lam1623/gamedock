# GameDock

A native Linux game library with a searchable public catalog, selected downloads, archive extraction, isolated Proton preparation and persistent desktop launchers.

Delivery surface: a standalone PySide6/Qt Widgets desktop window, not a web service or a technical dashboard.

Visual direction: a compact dark library and catalog with neutral surfaces, one warm gold accent and Spanish-first controls (English is also available).

Game executables, commercial assets, user libraries, credentials, prefixes and save files stay outside this repository.

## Install and open

Use the shared Python environment and install from the stable checkout:

```bash
/home/lino/.venv/bin/python scripts/install_app.py
```

The installer installs this package and its Python dependencies into the shared environment, then writes a GameDock entry to the applications menu and the user's configured Desktop. It refuses to replace an unrelated application's entry. Open that entry or run `/home/lino/.venv/bin/gamedock`.

On Ubuntu/X11, Qt needs `libxcb-cursor0`, `libxcb-icccm4` and `libxcb-keysyms1` (their render/image dependencies are installed automatically). Archive support also needs the native `libarchive.so.13` library. Native games with a read-only installation folder require working `bubblewrap`/`bwrap` and unprivileged user namespaces; missing or unusable enforcement is an actionable error, never a silent writable fallback. Windows games need an installed Proton build and its matching runtime, currently reused from Steam Flatpak.

If Qt reports a display-plugin failure, inspect `libqxcb.so` with `ldd` and test a real desktop window. An offscreen test does not prove desktop readiness.

## Linux packages

Every push to [lam1623/gamedock](https://github.com/lam1623/gamedock) runs the GitHub Actions workflow [`linux-packages.yml`](.github/workflows/linux-packages.yml):

1. Ruff and the test suite, on the exact dependency versions the packages ship.
2. A `.deb`, an `.rpm` and an Arch `.pkg.tar.zst`, built in a clean Debian 13 container.
3. Each package installed with the distribution's own package manager in a clean container of Ubuntu 22.04, 24.04 and 26.04, Debian 12 and 13, Fedora 44 and 45, openSUSE Tumbleweed and Leap 16.0, and Arch. There the installed app must resolve every system library its Qt parts load, run its CLI, extract an archive through libarchive, find bubblewrap and open its real window on an X server (Xvfb, xcb). Removing the package must leave nothing behind.
4. The packages are the run's `gamedock-packages` artifact. A tag `v<version>` matching `pyproject.toml` also publishes them, with `SHA256SUMS`, as a GitHub release.

Install a downloaded package:

```bash
sudo apt install ./gamedock_0.1.1-1_amd64.deb                          # Ubuntu, Debian
sudo dnf install ./gamedock-0.1.1-1.x86_64.rpm                         # Fedora
sudo zypper install --allow-unsigned-rpm ./gamedock-0.1.1-1.x86_64.rpm # openSUSE
sudo pacman -U ./gamedock-0.1.1-1-x86_64.pkg.tar.zst                   # Arch
```

Then open GameDock from the applications menu or run `gamedock`. The packages are unsigned.

A package installs a self-contained CPython 3.14 with the app and its hash-pinned wheels ([`packaging/requirements.txt`](packaging/requirements.txt)) under `/opt/gamedock`, and the `gamedock` command. The app is not frozen into one binary, because it starts its game workers and shortcuts as `<python> -m gamedock`. Wheels are resolved for `manylinux_2_34`, so any x86_64 distribution with glibc 2.34 or newer can run it. The system libraries (libarchive, bubblewrap, the X11/xcb, GL, font and D-Bus libraries Qt needs) are package dependencies. A packaged install is not a git checkout: the in-app update reports that it must be updated by hand, which means installing the newer package.

Build and check the packages locally with Docker, as CI does:

```bash
mkdir -p dist
docker run --rm -v "$PWD:/src:ro" -v "$PWD/dist:/out" debian:13 bash -euo pipefail -c '
  apt-get update -qq && apt-get install -y -qq --no-install-recommends ca-certificates curl
  /src/packaging/tools.sh /usr/local/bin && /src/packaging/build.sh /out'
docker run --rm -v "$PWD:/src:ro" fedora:45 /src/packaging/verify.sh /src/dist/gamedock-0.1.1-1.x86_64.rpm
```

After changing `[project] dependencies`, regenerate `packaging/requirements.txt` with the command in its header; the build fails while the lock no longer satisfies `pyproject.toml`.

## Library

- Add a local Windows `.exe` or executable native Linux game. A registration references the existing game; it does not copy it.
- Prepare Windows games using an installed Proton build and its actual matching runtime. Bundled Visual C++ x64 prerequisites use that same private prefix. A newer installed VC++ version is not a preparation failure.
- Launch and inspect actual process state, exit code and bounded/redacted logs. Cross-process reservations prevent overlapping GUI/CLI/desktop requests from starting the same registered game twice.
- Close the app without closing its detached game worker. Reopening the app reconciles the recorded process identity, not just a reused PID.
- Create trusted menu/Desktop shortcuts that target the installed module and stable game ID, not a feature worktree.
- Use Unreal-specific fullscreen/renderer options only for Unreal profiles; generic executables receive their own explicit arguments.
- Remove a registration without deleting game binaries, prefixes or saved data.

Satisfactory's existing verified local setup can be imported without moving its prefix or saves:

```bash
/home/lino/.venv/bin/gamedock import-satisfactory --workspace /home/lino/AI/personal/games
```

The imported setup's historical single-player/menu/world evidence is separate from the app's harmless runner fixtures and from any newly downloaded title. Preparation and process startup are not gameplay certification.

## Catalog and selected downloads

Open **Catálogo** and **Escanear** to index the public `https://repack-games.com/` post sitemaps. Search and pagination read the local cache. The protected WordPress REST API and disallowed site-search routes are not used.

A count is **indexed pages**, not unique games, verified compatible builds or downloaded payloads. Labels initially come from URL slugs. Selecting a page reads its actual heading and published mirror buttons; **Ficha consultada / Page loaded** means only that metadata was read. It does not authenticate the payload or verify Linux compatibility.

1. Choose an actual mirror. Supported automatic attempts currently include direct public binary HTTP(S), Pixeldrain's public read/download API and MediaFire's download button when accessible. Gofile, Datanodes, MEGA and other unsupported/gated hosts are labeled manual and open in the browser only on an explicit click. Dead links, captchas, HTTP blocks and premium/account requirements remain real limitations, not successful downloads.
2. **Descargar** transfers only the selected supported mirror into an owned job directory with progress, cancellation, available-space and length checks. HTML returned by a hosted page is not saved as a fake archive. The SHA256 records the bytes received; it is not a publisher signature or malware clearance. There is no mass game download and no resume in this release.
3. **Extraer** validates paths, entry types, declared sizes and disk space, then expands into a new private staging directory. Traversal, absolute paths, links, device entries and unrelated overwrites are rejected. ZIP, 7z, TAR and ISO were exercised with real fixtures; RAR5 was also exercised with an official libarchive fixture. Encrypted and multipart archives are rejected actionably. A large solid archive is read twice and can take time.
4. Choose an actual discovered executable and **Agregar a biblioteca**, then use the existing Prepare/Play/Shortcut workflow. Nothing downloaded or extracted runs automatically. A detected setup program is labeled as an installer, not as an installed or compatible game. Installing it does not by itself identify the final game executable; edit/add that executable in the existing library workflow afterward.

Most mirrors on this source are external hosted pages. The catalog is usable even when a particular mirror needs manual browser interaction; automatic downloading is not promised for every source link. A browser-downloaded archive can be extracted with an external archive manager and its real executable added through **Añadir juego**. No store entitlement or DRM mechanism is patched or emulated.

## State and preservation

Default root: `$XDG_DATA_HOME/gamedock` or `~/.local/share/gamedock`.

- Library records and process identities are independent of the catalog database.
- Catalog index and download queue: `<data-root>/catalog/catalog.sqlite3`.
- Download archives and extracted payloads: `<data-root>/catalog/jobs/<job-id>/`.
- Private per-game prefixes, user data, caches and logs: `<data-root>/games/<game-id>/`, unless an imported profile explicitly retains external paths.

Original installation folders are read-only by default through the actual Windows/native runner boundary. A game that genuinely needs beside-executable writes requires the explicit writable-directory option. A mutable prefix/userdata/state path cannot alias or contain the protected installation root and silently undo that choice. This protects that directory's normal writes; it is not a malware sandbox for arbitrary native programs.

Keep prefixes and userdata when cleaning caches: they can contain prerequisites and saves. Logs and state can be personal data and never belong in Git. Game compatibility, online play, external host availability and store authentication remain separate questions.

## Development and verification

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests -q
/home/lino/.venv/bin/ruff check src scripts tests
```

The parent integration includes a real controlled HTTP ZIP, compiled ELF fixture, native Qt UI actions, validated extraction, explicit registration, read-only bwrap execution, process survival after the entire Qt app exits, trusted desktop launch and duplicate-instance refusal. Separate private Wine `cmd.exe` tests exercise the real installed Steam Flatpak/Proton chain, VC++ preparation and actual read-only versus explicit-writable permissions. These are integration fixtures, not commercial-game compatibility results.

Read the [library contract](docs/contract.md), [catalog contract](docs/catalog-contract.md), [review fixes](docs/review-fixes.md) and the release evidence kept locally under `docs/evidence/` (not in git). The broader game workspace context is `/home/lino/AI/obsidian/vault/01 Projects/Personal/MEMORY.md`.

Implementation and live release verification: [issue 1](https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/1). Pre-release correctness fixes: [issue 2](https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/2).
