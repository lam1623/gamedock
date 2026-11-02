# GameDock

A local Linux desktop game library with isolated Proton setup, runtime diagnostics and desktop launchers.

Delivery surface: a standalone native desktop window, not a web service or a technical dashboard.

Visual direction: a compact dark game library with neutral surfaces, one warm gold accent and Spanish-first controls.

Game executables, commercial assets, user libraries, credentials, prefixes and save files stay outside this repository.

## Run locally

Use the shared Python environment and install from the stable checkout:

```bash
/home/lino/.venv/bin/python scripts/install_app.py
```

On Ubuntu/X11, Qt also needs the native libraries `libxcb-cursor0`, `libxcb-icccm4` and `libxcb-keysyms1` (their image/render dependencies are pulled in automatically). If Qt reports a platform-plugin failure, inspect `libqxcb.so` with `ldd` instead of treating an offscreen test as desktop readiness.

This installs the package into the shared environment and writes a GameDock entry in the applications menu and the user's configured Desktop. It does not replace another application's existing entry. Open GameDock from that entry or run `/home/lino/.venv/bin/gamedock`.

## Workflows

- Add a local Windows `.exe` or executable native Linux game. The library stores registrations, not copies of game files.
- Prepare a Windows game using an installed Proton build and its actual matching runtime. Bundled Visual C++ x64 prerequisites use that same private prefix.
- Launch, inspect real process state and view bounded diagnostics. A prepared environment or a spawned process is not proof of gameplay compatibility.
- Create trusted menu/Desktop shortcuts pointing to the stable game ID, not a transient feature worktree.
- Use the Unreal profile for fullscreen and renderer arguments. Generic executables receive only their explicit arguments.
- Remove a registration without deleting game data, prefixes or saves.

Satisfactory's existing local setup can be registered without moving its prefix or saves:

```bash
/home/lino/.venv/bin/gamedock import-satisfactory --workspace /home/lino/AI/personal/games
```

## State and limits

The default library is under `$XDG_DATA_HOME/gamedock` or `~/.local/share/gamedock`. Prefixes, game user data, caches and logs are separate from the original game directory. Imported external prefix/userdata paths remain where they are. Keep prefixes and user data when cleaning caches: they may contain installed prerequisites and save files.

The first release uses already installed Proton/runtime components. It is a local registration, preparation and diagnostic tool, not a universal compatibility guarantee or a game-store replacement. Games that write beside their executable require the explicit writable-directory option. Online/store authentication remains separate from offline startup; no entitlement mechanism is patched or emulated. Logs and state are personal data and never belong in Git.

## Development

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src /home/lino/.venv/bin/python -m pytest tests -q
/home/lino/.venv/bin/ruff check src scripts tests
```

Read [the integration contract](docs/contract.md) for the Service and native UI boundaries. The canonical cross-project game context is `/home/lino/AI/obsidian/vault/01 Projects/Personal/MEMORY.md`.

Implementation and verification are tracked in [issue 1](https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/1).
