"""A game's software section (#13) offscreen: what it runs on, and choosing runner and renderer.

On the contract fakes for the widget's states, and once on the real GameService over a fixture Steam
tree to show a choice made in the section reaches the next launch command. Nothing is executed.
"""

from __future__ import annotations

import shutil
import threading

import pytest
from fakes_redesign import FakeGameService
from PySide6.QtWidgets import QComboBox, QLabel
from test_components import _write, build_pe
from test_components import home as steam_home  # noqa: F401  (fixture re-exported on purpose)

from gamedock import runner
from gamedock.service import GameService
from gamedock.ui.components_view import GameSoftwareSection

BETA = "native:Proton 9.0 (Beta)"


def _section(qtbot, service, game: dict, language="es") -> GameSoftwareSection:
    section = GameSoftwareSection(service, game["id"], language)
    qtbot.addWidget(section)
    section.resize(1100, 500)
    section.refresh(game)
    qtbot.waitUntil(lambda: section.info is not None or section.status.isVisibleTo(section), timeout=5000)
    qtbot.waitUntil(lambda: not section.tasks.is_busy("read"), timeout=5000)
    section.show()
    return section


def _choose(qtbot, section: GameSoftwareSection, combo: QComboBox, value: str) -> None:
    index = combo.findData(value)
    assert index >= 0, value
    combo.setCurrentIndex(index)
    combo.activated.emit(index)
    qtbot.waitUntil(lambda: not section.tasks.is_busy("save") and not section.tasks.is_busy("read"), timeout=5000)


def _games(service):
    games = service.list_games()
    return games[0], games[1]  # unreal, generic


def test_hidden_until_the_first_read_then_shows_runner_versions_and_choices(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=2)
    unreal, _generic = _games(service)
    section = GameSoftwareSection(service, unreal["id"])
    qtbot.addWidget(section)
    assert section.isHidden()
    section = _section(qtbot, service, unreal)
    assert not section.isHidden()
    combo = section.runner_combo
    items = [combo.itemText(i) for i in range(combo.count())]
    # short choices (the column is narrow); the version shows on hover, and the line below says
    # which runner Automático resolves to (parent's fix of the clipped combo, see test_game_software_fit)
    assert items == ["Automático", "Proton - Experimental"]
    assert combo.itemData(1, 3) == "experimental-11.0-20261014"  # ToolTipRole
    assert combo.currentData() == "auto"
    assert section.layers_label.text() == "Proton - Experimental · Wine 11.0 · DXVK 3.1.1-97 · VKD3D-Proton 1.1-5656"
    renderer = section.renderer_combo
    assert [renderer.itemData(i) for i in range(renderer.count())] == ["auto", "dx11", "dx12", "vulkan"]
    assert renderer.currentData() == "dx12" and not renderer.isHidden()
    assert section.d3d_label.text().startswith("DirectX 11, DirectX 12 y Vulkan: Unreal los carga al iniciar")
    assert section.prefix_label.text() == "Creado con Proton - Experimental 11.0-100"
    assert section.deps_label.text() == "Microsoft Visual C++ 2015-2022 Redistributable (x64) - 14.42.34438"
    assert section.dlls_label.text() == "Las DLL de DirectX son las de Wine"
    assert section.details.isHidden()
    section.info_button.click()
    assert not section.details.isHidden() and "system.reg" in section.details.text()


def test_choosing_saves_to_the_record_and_tells_the_page(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=2)
    unreal, _ = _games(service)
    section = _section(qtbot, service, unreal)
    emitted = []
    section.record_changed.connect(emitted.append)
    _choose(qtbot, section, section.renderer_combo, "dx11")
    assert ("set_game_software", unreal["id"], None, "dx11") in service.calls
    assert service.get_game(unreal["id"])["renderer"] == "dx11"
    assert emitted and emitted[-1]["renderer"] == "dx11"
    assert section.status.text() == "Se usará en el próximo Jugar y Preparar."
    assert section.renderer_combo.currentData() == "dx11"  # re-read after the save
    _choose(qtbot, section, section.runner_combo, "flatpak:Proton - Experimental")
    assert service.get_game(unreal["id"])["runtime_id"] == "flatpak:Proton - Experimental"
    assert section.runner_combo.currentData() == "flatpak:Proton - Experimental"


def test_a_game_without_renderer_flags_says_the_game_chooses(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=2)
    _, generic = _games(service)
    section = _section(qtbot, service, generic)
    assert section.renderer_combo.isHidden() and not section.renderer_fixed.isHidden()
    assert section.renderer_fixed.text() == "Lo elige el juego"
    assert section.d3d_label.text() == "DirectX 11, según las importaciones del ejecutable"


def test_a_linux_game_shows_one_line(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=1)
    game = service.list_games()[0]
    service.update_game(game["id"], {"platform": "linux"})
    section = _section(qtbot, service, service.get_game(game["id"]))
    assert not section.linux_label.isHidden()
    assert not section.runner_combo.isVisibleTo(section) and not section.prefix_label.isVisibleTo(section)


def test_a_refused_save_shows_why_and_restores_the_choice(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=2)
    unreal, _ = _games(service)

    def refuse(game_id, **values):
        raise ValueError("Ese runner no está disponible")

    section = _section(qtbot, service, unreal)
    service.set_game_software = refuse
    _choose(qtbot, section, section.renderer_combo, "vulkan")
    assert section.status.property("role") == "error"
    assert "Ese runner no está disponible" in section.status.text()
    assert section.renderer_combo.currentData() == "dx12"


def test_reads_and_saves_run_off_the_gui_thread(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=2)
    unreal, _ = _games(service)
    threads = []
    read, save = service.game_software, service.set_game_software

    def reading(game_id):
        threads.append(threading.current_thread())
        return read(game_id)

    def saving(game_id, **values):
        threads.append(threading.current_thread())
        return save(game_id, **values)

    service.game_software, service.set_game_software = reading, saving
    section = _section(qtbot, service, unreal)
    _choose(qtbot, section, section.renderer_combo, "dx11")
    assert len(threads) >= 3 and threading.main_thread() not in threads


def test_english_parity(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=2)
    unreal, _ = _games(service)
    section = _section(qtbot, service, unreal, "en")
    assert section.runner_combo.itemText(0) == "Automatic"
    assert section.layers_label.text().startswith("Proton - Experimental · Wine ")
    assert section.prefix_label.text() == "Created with Proton - Experimental 11.0-100"
    assert [w.text() for w in section.findChildren(QLabel) if w.text() == "Graphics mode"]


@pytest.fixture
def real(steam_home, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOME", str(steam_home))
    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "/usr/bin/flatpak" if name == "flatpak"
                        else real_which(name, *a, **k))
    monkeypatch.setattr(runner, "session_env", lambda base: dict(base))
    return GameService(tmp_path / "data")


def test_a_choice_in_the_section_reaches_the_next_launch_command(qtbot, real, tmp_path):
    root = tmp_path / "games" / "Factory"
    exe = _write(root / "FactoryGame.exe", build_pe(["KERNEL32.dll"]))
    for module in ("D3D11RHI", "D3D12RHI", "VulkanRHI"):
        _write(root / "Engine" / "Binaries" / "Win64" / f"FactoryGame-{module}-Win64-Shipping.dll", b"MZ")
    game = real.add_game({"name": "Factory", "exe": str(exe), "engine": "unreal", "renderer": "dx12",
                          "prefix_path": str(tmp_path / "prefix")})
    section = _section(qtbot, real, game)
    assert section.prefix_label.text() == "Aún no existe; Preparar lo crea."
    ids = [section.runner_combo.itemData(i) for i in range(section.runner_combo.count())]
    assert ids == ["auto", "flatpak:Proton - Experimental", "flatpak:GE-Proton10-25", BETA]
    _choose(qtbot, section, section.runner_combo, BETA)
    _choose(qtbot, section, section.renderer_combo, "vulkan")
    record = real.get_game(game["id"])
    assert record["runtime_id"] == BETA and record["renderer"] == "vulkan"
    cmd = real._command(record)
    assert any(a.endswith("Proton 9.0 (Beta)/proton") for a in cmd.argv)
    assert "-vulkan" in cmd.argv and "-dx12" not in cmd.argv
    assert section.layers_label.text() == "Wine 9.0 · DXVK 2.4-1 · VKD3D-Proton 2.13"
