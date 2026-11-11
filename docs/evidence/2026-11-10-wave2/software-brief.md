# Brief: #13 the software that runs each game (child: software)

Issue: https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/13 (his words, the parent's reading and the
acceptance list). Read `docs/evidence/2026-11-10-redesign/COMMON.md`, then `docs/evidence/2026-11-10-wave2/WAVE.md`.
Branch `feat/13-software`, worktree `/home/lino/AI/personal/games/apps/worktrees/gamedock/feat-13-software`.

## Measured (parent, his machine, read-only)

- `GameService.list_runtimes()` returns one runner: `{"id": "flatpak:Proton - Experimental", "name": "Proton -
  Experimental", "backend": "flatpak", "proton_path": ".../steamapps/common/Proton - Experimental/proton",
  "runtime_path": ".../steamapps/common/SteamLinuxRuntime_4/_v2-entry-point", "steam_root":
  "/home/lino/.var/app/com.valvesoftware.Steam/.local/share/Steam", "available": true}`. The same `steamapps/common`
  also holds "Proton Hotfix", "SteamLinuxRuntime_4" and "SteamLinuxRuntime_sniper"; no `compatibilitytools.d` yet.
  Find why Proton Hotfix is missing (`runner.py`).
- Proton Experimental: `version` = `1791989105 experimental-11.0-20261014`; `files/lib/wine/` holds `dxvk`,
  `vkd3d-proton`, `nvapi`, ...; `dxvk/` and `vkd3d-proton/` each have a `version` file.
- Satisfactory's prefix `/home/lino/AI/personal/games/.tmp/satisfactory-linux/state/compatdata` (read-only): `config_info`
  (first line `11.0-100`, then Proton paths), `version` (`11.0-100`), `pfx/system.reg` Uninstall keys list Microsoft
  Visual C++ 2015-2022 Redistributable (x64) 14.42.34438 and its two runtimes. Preparation installs the game's own VC++
  redist (`service._prepare_windows`, `runner.find_redist`).
- Records carry `runtime_id`, `renderer` (`auto`, `dx12`, `dx11`, `vulkan`: the edit dialog's `RENDERERS`, offered for
  Unreal games), `fullscreen`, `engine`, `platform`. The hero's facts line reads "Windows · Proton - Experimental ·
  DirectX 12 · Pantalla completa".
- Slots: `SoftwarePage` (`READY`, `refresh()`) and `GameSoftwareSection` (`refresh(game)`), see WAVE.md.

## Work, in order (commit after each)

1. Inventory (`components.py`, read-only, nothing executed): every runner (Steam Flatpak and native Steam libraries from
   `libraryfolders.vdf`, `compatibilitytools.d` of both, plus what `runner.py` already finds) with name, kind,
   version, Wine version when readable without running it, DXVK and VKD3D-Proton versions, path and availability; per
   prefix, the Proton version that built it and the installed dependencies (registry Uninstall keys: name, version,
   plus notable DLLs such as d3dx9, d3dcompiler, xinput, xaudio), saying how each was detected; per game exe, the
   Direct3D versions it imports (PE import table parsed in Python, bounded read; when the engine loads Direct3D at run
   time, as Unreal does, say so instead of guessing). Proton Hotfix becomes a choice. RED tests on fixture trees first.
   New `GameService` methods: name them yourself and add them to `docs/redesign-contract.md`.
2. Fill `SoftwarePage` and set `READY = True`: the runners as one table card (compact rows, state in cells), each with
   its versions and the games that use it; one short line per translation layer (DirectX 9-11 to Vulkan, DirectX 12 to
   Vulkan), details behind an (i). Every read in a worker. Strings in `ui/software_strings.py`.
3. Fill `GameSoftwareSection`: runner and renderer in use with their versions, the Direct3D the game imports, the
   prefix's dependencies; choose the runner (every available one) and the renderer (where the game supports it), saved
   to the record and used by the next Jugar and Preparar. Tests through the launch command builder; nothing executed.
4. More versions behind a click: GE-Proton releases (GitHub, allow-listed hosts only), the download checked against the
   release's sha512 file, extracted safely into the matching `compatibilitytools.d` with progress, cancel and a disk
   space check, in a worker; the new runner then appears in both lists. Tests with a local server and fixture
   tarballs. If time runs short, stop at a clean commit and list what remains.
5. Real-data captures of the Software page and of Satisfactory's section at 1440x900 (a copy of `realpreview.py` that
   opens them; the inventory reads his machine read-only). Look at them and score them honestly in the handoff.

Smallest change that satisfies the issue; no new dependency (parse PE and VDF in Python).
