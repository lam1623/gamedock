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

Verified: `tests/test_components.py` (15) and `tests/test_software_service.py` (9) on fixture trees.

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

Verified: `tests/test_software_ui.py` (13), `tests/test_software_slot.py` (5); full gate on milestone 1
(`gdgate-software-212813`): 889 passed, 0 failed.
