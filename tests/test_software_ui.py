"""Software page (#13) offscreen on the contract fakes: runner table, layers, details, states.

Every read must run in the page's worker, never on the GUI thread.
"""

from __future__ import annotations

import re
import threading

import pytest
from fakes_redesign import FakeGameService
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from gamedock.ui import software_strings
from gamedock.ui.components_view import SoftwarePage
from gamedock.ui.software_strings import SoftwareText, short_version

EXP = "flatpak:Proton - Experimental"
HOTFIX = "flatpak:Proton Hotfix"


def _page(qtbot, service, language="es") -> SoftwarePage:
    page = SoftwarePage(service, language)
    qtbot.addWidget(page)
    page.resize(1208, 800)
    page.show()
    return page


def _loaded(qtbot, page: SoftwarePage) -> SoftwarePage:
    page.refresh()
    qtbot.waitUntil(lambda: not page.tasks.is_busy("inventory"), timeout=5000)
    # rows added to a shown page become visible through Qt's queued show (QLayout::addChildWidget):
    # let it run, or a loaded machine checks visibility before it (seen once in a full suite)
    for _ in range(3):
        QApplication.processEvents()
    return page


def _find(page: QWidget, cls, name: str):
    found = page.findChild(cls, name)
    assert found is not None, name
    return found


def _texts(widget: QWidget, name: str) -> list[str]:
    return [w.text() for w in widget.findChildren(QLabel, name)]


def test_strings_tables_match_and_carry_no_dashes_or_arrows():
    tables = software_strings.STRINGS
    assert set(tables) == {"es", "en"} and set(tables["es"]) == set(tables["en"])
    for table in tables.values():
        for key, text in table.items():
            assert text.strip(), key
            assert "—" not in text and "–" not in text, key
            assert not re.search(r"[←-⇿▶◀]|->|<-", text), key


def test_short_versions_read_like_people_say_them():
    assert short_version("v3.1.1-97-ga78a467ca") == "3.1.1-97"
    assert short_version("vkd3d-1.1-5656-g0bb64c56c") == "1.1-5656"
    assert short_version("v2.14.1") == "2.14.1"
    assert short_version("GE-Proton10-25") == "GE-Proton10-25"
    assert short_version("") == ""
    text = SoftwareText("es")
    assert text.count("sw.ready", 1) == "1 listo" and text.count("sw.ready", 3) == "3 listos"
    assert text.join(["A", "B", "C"]) == "A, B y C"


def test_the_page_lists_every_runner_with_versions_games_and_state(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=2)
    page = _loaded(qtbot, _page(qtbot, service))
    assert page.state_label.text() == "2 runners · 1 listo"
    exp = _find(page, QWidget, f"runnerRow:{EXP}")
    assert exp.isVisible()
    cells = _texts(page.table, "runnerCell:dxvk")
    assert "3.1.1-97" in cells and "1.1-5656" in _texts(page.table, "runnerCell:vkd3d")
    assert "experimental-11.0-20261014" in _texts(page.table, "runnerCell:version")
    assert "11.0" in _texts(page.table, "runnerCell:wine")
    states = _texts(page.table, "runnerCell:state")
    assert states == ["Listo", "No instalado"]
    games = _texts(page.table, "runnerCell:games")
    assert games == ["Northwind Foundry, Cinder Valley", "Ninguno"]  # they follow the default runner


def test_details_stay_behind_the_info_button(qtbot, tmp_path):
    page = _loaded(qtbot, _page(qtbot, FakeGameService(tmp_path, games=1)))
    details = page.details[HOTFIX]
    assert not details.isVisible()
    _find(page, QPushButton, f"runnerInfo:{HOTFIX}").click()
    assert details.isVisible()
    shown = " ".join(w.text() for w in details.findChildren(QLabel))
    assert "Instálalo de nuevo desde Steam" in shown and "Proton Hotfix" in shown
    _find(page, QPushButton, f"runnerInfo:{HOTFIX}").click()
    assert not details.isVisible()


def test_layers_are_one_line_each_with_details_behind_info(qtbot, tmp_path):
    page = _loaded(qtbot, _page(qtbot, FakeGameService(tmp_path, games=1)))
    dxvk = _find(page, QWidget, "layerRow:dxvk")
    labels = [w.text() for w in dxvk.findChildren(QLabel)]
    assert "DXVK" in labels and "DirectX 9, 10 y 11 sobre Vulkan" in labels
    assert _find(page, QLabel, "layerVersions:dxvk").text() == "3.1.1-97 en Proton - Experimental"
    assert _find(page, QLabel, "layerVersions:vkd3d").text() == "1.1-5656 en Proton - Experimental"
    detail = _find(page, QLabel, "layerDetails:vkd3d")
    assert not detail.isVisible()
    _find(page, QPushButton, "layerInfo:vkd3d").click()
    assert detail.isVisible() and "Direct3D 12" in detail.text()


def test_english_parity(qtbot, tmp_path):
    page = _loaded(qtbot, _page(qtbot, FakeGameService(tmp_path, games=1), "en"))
    assert page.state_label.text() == "2 runners · 1 ready"
    assert _texts(page.table, "runnerCell:state") == ["Ready", "Not installed"]
    assert page.runners_title.text() == "Runners" and page.layers_title.text() == "Translation layers"


def test_the_inventory_is_read_off_the_gui_thread(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=1)
    threads = []
    original = service.software_inventory

    def recording(**kwargs):
        threads.append(threading.current_thread())
        return original(**kwargs)

    service.software_inventory = recording
    _loaded(qtbot, _page(qtbot, service))
    assert threads and threads[0] is not threading.main_thread()


def test_a_failed_read_shows_its_reason(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=1)

    def broken(**_kwargs):
        raise OSError("disco ilegible")

    service.software_inventory = broken
    page = _loaded(qtbot, _page(qtbot, service))
    assert page.message.isVisible() and "disco ilegible" in page.message.text()
    assert not page.table.isVisible()


def test_no_runners_says_what_to_do(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=1)
    service.software_inventory = lambda **_k: {"runners": [], "layers": [], "unmatched": []}
    page = _loaded(qtbot, _page(qtbot, service))
    assert "Instala Proton desde Steam" in page.message.text() and not page.table.isVisible()


def test_a_game_on_a_missing_runner_is_named(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=1)
    base = service.software_inventory()
    base["unmatched"] = [{"id": "x", "name": "Viejo", "auto": False, "runtime_id": "flatpak:Proton 7.0"}]
    service.software_inventory = lambda **_k: base
    page = _loaded(qtbot, _page(qtbot, service))
    assert page.message.text() == "Viejo usa un runner que no está: flatpak:Proton 7.0"


@pytest.mark.parametrize("service", [object()])
def test_a_service_without_the_inventory_is_handled(qtbot, service):
    page = _page(qtbot, service)
    page.refresh()
    assert page.message.isVisible() and not page.tasks.is_busy("inventory")


def test_refresh_while_reading_does_not_start_a_second_read(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=1)
    gate = threading.Event()
    calls = []
    original = service.software_inventory

    def slow(**kwargs):
        calls.append(1)
        gate.wait(5)
        return original(**kwargs)

    service.software_inventory = slow
    page = _page(qtbot, service)
    page.refresh()
    page.refresh()
    gate.set()
    qtbot.waitUntil(lambda: not page.tasks.is_busy("inventory"), timeout=5000)
    assert calls == [1]


# ---- more versions (GE-Proton) ------------------------------------------------------------------


def _open_more(qtbot, page: SoftwarePage):
    button = _find(page, QPushButton, "softwareMoreButton")
    assert button.isVisible()
    button.click()
    qtbot.waitUntil(lambda: page.more.releases is not None, timeout=5000)
    return page.more


def test_more_versions_lists_releases_and_downloads_nothing_before_a_click(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=1)
    page = _loaded(qtbot, _page(qtbot, service))
    more = _open_more(qtbot, page)
    assert more.isVisible()
    assert "/steam/compatibilitytools.d" in more.hint.text() and "se comprueba" in more.hint.text()
    assert set(more.rows) == {"GE-Proton11-12", "GE-Proton11-11"}
    meta = [w.text() for w in _find(page, QWidget, "release:GE-Proton11-12").findChildren(QLabel)]
    assert "2026-11-03 · 567 MB" in meta
    assert [c for c in service.calls if c[0] in ("runner_releases", "install_runner")] == [("runner_releases",)]


def test_installing_shows_progress_then_the_runner_appears(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=1)
    service.install_gate = threading.Event()
    page = _loaded(qtbot, _page(qtbot, service))
    more = _open_more(qtbot, page)
    _find(page, QPushButton, "releaseInstall:GE-Proton11-12").click()
    row = more.rows["GE-Proton11-12"]
    assert row["bar"].isVisible() and row["cancel"].isVisible() and not row["install"].isVisible()
    assert not more.rows["GE-Proton11-11"]["install"].isEnabled()  # one install at a time
    qtbot.waitUntil(lambda: row["phase"].text().startswith("Descargando"), timeout=5000)
    assert row["phase"].text() == "Descargando 283 MB de 567 MB" and row["bar"].value() == 500
    service.install_gate.set()
    qtbot.waitUntil(lambda: not more.installing, timeout=5000)
    assert more.status.text() == "GE-Proton11-12 instalado. Ya se puede elegir en cada juego."
    assert more.rows["GE-Proton11-12"]["done"].isVisible()
    qtbot.waitUntil(lambda: not page.tasks.is_busy("inventory"), timeout=5000)
    assert page.findChild(QWidget, "runnerRow:flatpak:GE-Proton11-12-x86_64") is not None


def test_cancel_stops_the_install(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=1)
    service.install_gate = threading.Event()
    page = _loaded(qtbot, _page(qtbot, service))
    more = _open_more(qtbot, page)
    _find(page, QPushButton, "releaseInstall:GE-Proton11-11").click()
    _find(page, QPushButton, "releaseCancel:GE-Proton11-11").click()
    service.install_gate.set()
    qtbot.waitUntil(lambda: not more.installing, timeout=5000)
    assert more.status.text() == "Instalación de GE-Proton11-11 cancelada."
    assert more.rows["GE-Proton11-11"]["install"].isVisible()


def test_a_failed_install_says_why(qtbot, tmp_path):
    service = FakeGameService(tmp_path, games=1)
    service.install_error = "La descarga no coincide con la suma de comprobación de la versión; no se instaló"
    page = _loaded(qtbot, _page(qtbot, service))
    more = _open_more(qtbot, page)
    _find(page, QPushButton, "releaseInstall:GE-Proton11-12").click()
    qtbot.waitUntil(lambda: not more.installing, timeout=5000)
    assert more.status.property("role") == "error"
    assert more.status.text().startswith("No se instaló GE-Proton11-12: La descarga no coincide")


def test_more_versions_is_hidden_without_the_backend(qtbot):
    page = _page(qtbot, object())
    assert page.more_button.isHidden()
