# #13 software: handoff (child: software, branch `feat/13-software`)

Brief: `docs/evidence/2026-11-10-wave2/software-brief.md`. Contract additions: `docs/redesign-contract.md`,
section "Software (#13, second wave)".

## Milestone 1: read-only inventory (`src/gamedock/components.py`)

What works:

- Runners from Steam Flatpak and native Steam (every library in `libraryfolders.vdf`), `compatibilitytools.d` of each
  Steam root and the Flatpak's `data/Steam/compatibilitytools.d`. Per runner: name (`compatibilitytool.vdf`
  display name when present), kind, Proton version (`version` file), Wine version (string inside
  `files/lib*/wine/*-unix/ntdll.so`, bounded scan, never run), DXVK, VKD3D-Proton and DXVK-NVAPI versions (their
  `version` files), required Steam Linux Runtime, availability and reason, and how each value was read.
- Per prefix: the Proton version that built it (`version`, `config_info`) and which Proton folder (`config_info`
  paths); installed dependencies from `system.reg` Uninstall keys in both registry views (streamed, bounded to
  64 MiB, Wine escapes decoded; components such as the VC++ minimum/additional runtimes flagged, Wine's own
  entries flagged); notable DLL families in system32/syswow64 told apart as Wine builtins or native by the
  "Wine builtin DLL" PE marker.
- Per exe: import and delay-import tables parsed in Python (bounded seeks); for Unreal, which loads Direct3D at run
  time, the RHI modules shipped (`*-D3D11RHI-*`, `*-D3D12RHI-*`, `*-VulkanRHI-*`) are the evidence and the
  renderer choices.
- `GameService.software_inventory`, `game_software`, `set_game_software`; `list_runtimes` also returns available
  runners only the inventory sees.

Why Proton Hotfix was missing (measured on his machine, read-only): its folder is a 40 KB leftover
(`dist.lock`, `files/steampipe_fixups_mtime`, `__pycache__`), with no `proton` script, no `version`, no
`toolmanifest.vdf` and no `appmanifest_2180100.acf`; Steam's `config.vdf` maps no game to it. Steam removed the
tool. It is now listed as "not installed" (reason `incomplete`) and cannot be a working choice until it is
installed again from Steam (Steam > Library > Tools > Proton Hotfix). Discovery itself was right.

Real read on his machine (read-only, 0.16 s): Proton - Experimental `experimental-11.0-20261014`, Wine 11.0,
DXVK v3.1.1-97-ga78a467ca, VKD3D-Proton vkd3d-1.1-5656-g0bb64c56c, NVAPI v0.9.2-94-g0f26995, runtime
SteamLinuxRuntime_4; Satisfactory's prefix: built by Proton - Experimental 11.0-100, VC++ 2015-2022 x64
14.42.34438.0 plus its two runtimes, Wine Mono 11.3.0, d3dx9/d3dcompiler/xinput/xaudio Wine builtins, msvcp140
family native; Satisfactory's exe: Unreal RHIs DX11, DX12, Vulkan.

Verified: `tests/test_components.py` (15, now 16) and `tests/test_software_service.py` (8) on fixture trees.

## Milestone 2: Software page (`ui/components_view.py`, `ui/software_strings.py`)

`SoftwarePage.READY = True`, so the sidebar shows Software. The page reads `software_inventory()` on its own
`TaskRunner` (never on the GUI thread; a second refresh while reading is ignored) and shows: a one-line summary
("2 runners · 1 listo"), the runners as one table card (Runner with its place, Versión, Wine, DXVK, VKD3D-Proton,
Juegos, Estado with a dot and a word; full git-describe versions in tooltips), each row's details behind an (i)
(folder, Steam runtime, NVAPI, how versions were read; for a leftover: "Steam lo quitó y dejó la carpeta.
Instálalo de nuevo desde Steam para poder elegirlo."), one line per translation layer (DXVK: DirectX 9, 10 y 11
sobre Vulkan; VKD3D-Proton: DirectX 12 sobre Vulkan) with the version each runner brings and an (i), a note for
a game whose configured runner is gone, and error, empty and unsupported states. Spanish and English tables have
identical keys. `tests/test_software_slot.py` changed where it pinned READY=False (my area): it now checks the
entry shows, and still checks it hides when READY is False.

Verified: `tests/test_software_ui.py` (12), `tests/test_software_slot.py` (5); full gate on milestone 1
(`gdgate-software-212813`): 889 passed, 0 failed.

## Milestone 3: a game's software section (`GameSoftwareSection`)

Hidden until its first read (`game_software(game_id)` in its own worker; a refresh during a read re-reads once
after it). Shows, in one panel with a label column: Runner (a combo with "Automático (<runner it resolves
to>)" and every available runner with its version; a configured runner that is gone stays listed, disabled)
with the Wine, DXVK and VKD3D-Proton versions of the runner in use below it; Modo gráfico (a combo limited to
what the game supports: for Unreal, the RHIs it ships; "Lo elige el juego" otherwise); Direct3D (from the
imports, or "Unreal los carga al iniciar (módulos RHI incluidos)"); Prefix (which Proton built it, or "Aún no
existe; Preparar lo crea."); Instalado en el prefix (the installed redistributables, native DLL families; the
full list with components, Wine's own entries and how it was read behind the (i)). A Linux game shows one line.
Choosing saves through `set_game_software` in a worker, says "Se usará en el próximo Jugar y Preparar.", emits
`record_changed(record)` and re-reads; a refused save shows why and restores the choice.

Verified: `tests/test_game_software_ui.py` (8), including one on the real `GameService` over a fixture Steam tree
where choices made in the section reach `_command` (the launch command builder: the chosen Proton path and
`-vulkan`). Preparar with a chosen runner is covered in `tests/test_software_service.py`. Full gate on
milestone 3 (`gdgate-software-214434`): 910 passed, 0 failed.

Request for #12 (game page): connect `GameSoftwareSection.record_changed` to the page's record update so the
hero facts line ("Windows · Proton - Experimental · DirectX 12") follows a choice made in the section.

## Milestone 4: more versions behind a click (GE-Proton)

"Más versiones" on the Software page opens a card listing the five newest GE-Proton releases that ship an x86_64
tarball and its `.sha512sum` (one GitHub API request; nothing is downloaded until Instalar). Instalar runs
`install_runner(tag)` in a worker: free-space check (4x the tarball), checksum file, streamed download through
`catalog_http` with the host allowlist checked on every redirect hop, sha512 (and GitHub's sha256 digest)
verified, member-by-member extraction with the `data` filter plus our own path rules into a staging folder,
then a rename into `compatibilitytools.d` of the Steam that runs games now (on his machine the Flatpak's). The
row shows the phase ("Descargando 283 MB de 567 MB", "Comprobando", "Extrayendo"), a thin progress bar and
Cancelar; one install at a time; any failure or cancel removes the partial download and the staging folder.
When it ends the page re-reads the inventory and the new runner shows in the table and in every game's runner
choices (both read fresh).

Measured 2026-11-10 (bounded probes): the API lists `GE-Proton11-12-x86_64.tar.gz` (566,859,228 bytes) with
`GE-Proton11-12-x86_64.sha512sum` and a `sha256:` digest; release downloads redirect from `github.com` to
`release-assets.githubusercontent.com`; the tarball's first members (first 256 KB only) show one top folder
named like the tarball (`GE-Proton11-12-x86_64/`) and relative symlinks. Older releases use `<tag>.tar.gz`;
both namings are handled.

Verified: `tests/test_runner_install.py` (16) with a local HTTP server on 127.0.0.1 and fixture tarballs
(success, sha512 and sha256 mismatch, `..`, foreign top folder, absolute and escaping symlinks, a device node,
no `proton` script, cancel during download, no space before any request, already installed, a redirect off the
allowlist, end to end through `GameService` into the launch command); `tests/test_software_ui.py` (+5).
Not verified: a real GE-Proton download and install on his machine (a 567 MB write into Steam's folder was not
done without his click).

Later: `list_runtimes` (every Jugar, Preparar and diagnosis) now asks the inventory for runnable folders only,
without the Wine and layer version reads (`versions=False`); full gate on milestone 4 (`gdgate-software-215531`):
931 passed, 0 failed.

## Milestone 5: real-data captures (1440x900, reviewed)

Script: `/home/lino/AI/personal/games/.tmp/gamedock-wave2/software/software_preview.py` (a copy of
`realpreview.py`: copies his `gamedock.db` and catalog with the sqlite backup API into a fresh state folder with
catalog refresh and update checks off, builds the real `MainWindow` and `GameService`, opens Software; the
inventory reads his Steam folders and Satisfactory's prefix read-only; `--more` opens Más versiones, which makes
one GitHub API request; Instalar is never clicked, nothing is prepared or launched). The game section is mounted
on a stand-in page in the window's stack, where #12's game page will host it.

Captures (not committed; pictures go on the issue):
`/home/lino/AI/personal/games/.tmp/gamedock-wave2/software/final-es/` (`software`, `software-details`,
`software-more`, `game-software`, `game-software-details`, all `-1440x900.png`) and `final-en/` (same without
`software-more`). Timings on his machine: inventory 0.03-0.05 s, game section 0.05-0.7 s, release list 0.8-1.8 s.

What they show (his data): Proton - Experimental (Steam Flatpak) experimental-11.0-20261014, Wine 11.0, DXVK
3.1.1-97, VKD3D-Proton 1.1-5656, used by "Satisfactory (local) (auto)", Listo; Proton Hotfix (Steam Flatpak), No
instalado, with "Steam lo quitó y dejó la carpeta. Instálalo de nuevo desde Steam para poder elegirlo." behind
its (i); DXVK and VKD3D-Proton lines; Más versiones: GE-Proton11-12 ... 11-8 with date, size and Instalar.
Satisfactory: Runner "Automático (Proton - Experimental)", Wine 11.0 · DXVK 3.1.1-97 · VKD3D-Proton 1.1-5656,
Modo gráfico DirectX 12 (choices Automático, DirectX 11, DirectX 12, Vulkan from its RHIs), Direct3D "DirectX 11,
DirectX 12 y Vulkan: Unreal los carga al iniciar (módulos RHI incluidos)", Prefix "Creado con Proton -
Experimental 11.0-100", installed "Microsoft Visual C++ 2015-2022 Redistributable (x64) - 14.42.34438", "DLL
nativas: VC++".

Honest scores: Software page 7/10 (clear, compact, aligned columns, state as dot plus word, little text; weak
points: the Hotfix row is mostly empty cells, "Steam Flatpak" repeats under every name, the hint of Más versiones
carries a long path). Game section 7/10 (readable label column, choices where they act; weak points: the (i)
sits at the far right away from the list it opens, combos carry no visible arrow, which is the app-wide combo
style, and its final look depends on #12's page). In the English capture the sidebar stays Spanish because
`MainWindow` takes its language from its argument, not from settings: a capture-script limit, not #13.

## Not verified

- A real GE-Proton download and install on his machine: not done without his click (567 MB into Steam's folder).
  Only the first 256 KB of a real tarball were read (top folder, relative symlinks).
- A game actually started with a chosen runner or renderer: no Proton may run; verified through the launch command
  builder and the Preparar VC++ step with the process call recorded.
- That Steam Flatpak reads `~/.var/app/com.valvesoftware.Steam/data/Steam/compatibilitytools.d` (scanned as
  ProtonUp-Qt documents it); GameDock installs into the Steam root's `compatibilitytools.d`, which Steam reads.
- The section inside #12's real game page (captured on a stand-in page).

## Requests for the parent

1. #12: connect `GameSoftwareSection.record_changed(record)` to the game page's record update (hero facts line).
2. Issue #13: its measurement "Proton Hotfix is installed ... and is not listed" is refuted (40 KB leftover, Steam
   removed it); the acceptance item "Proton Hotfix is one of the choices" can only hold once he reinstalls it from
   Steam, and then it is listed and offered with no code change. Please update the issue text.
3. `runtimes.py` has no owner this wave: instead of editing it, `GameService.list_runtimes` adds runnable folders
   the inventory finds (the Flatpak's `data/Steam/compatibilitytools.d`). Fold that into `runtimes.discover`
   later if preferred.
4. The edit dialog's renderer row (`ui/dialogs.py`) still offers all four renderers for Unreal games; I left it
   unchanged (smallest change). The section offers only what the game ships, and `set_game_software` validates.
5. Keep or drop the capture script (scratch only; `docs/evidence/` is not in my ownership row).

## Final verification (code head `259329a`)

- Full suite through the queue, `gdgate-software-221034`: 932 passed, 0 failed (offline guard listed only its own
  expected refusals).
- Scoped (my six test files plus `tests/test_redesign_contract.py`, which pins the fakes): 88 passed.
- `ruff check src scripts tests`: clean.
- Commits: `6cc822a` RED inventory tests, `3105379` inventory and service methods, `b92de21` Software page,
  `d49395e` game section, `1d438e0` GE-Proton install, `259329a` launch paths skip version reads; this handoff
  and `docs/evidence/2026-11-10-wave2/software-result.json` in the next commit.
