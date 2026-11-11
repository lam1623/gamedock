"""#13 default runner in Settings: «Proton por defecto» applies to every game without a runner of its own.

Lino, 2026-11-11: «por defecto todo lo que va a estar en settings es lo que se va a aplicar a todos» and a game
made individual on its own page keeps its runner. Backend on the real GameService over a fixture Steam tree with
three usable runners (Proton - Experimental and GE-Proton10-25 in the Flatpak, Proton 9.0 (Beta) native); the
UI offscreen on the same service. Nothing is executed: the launch command builder and the installers' command
are the checks.
"""
# ruff: noqa: F811  (fixtures re-exported from other test modules are used as arguments)
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QListWidget,
    QPushButton,
    QStyle,
    QStyleOptionComboBox,
    QWidget,
)
from test_components import _write, build_pe
from test_components import home as steam_home  # noqa: F401  (fixture re-exported on purpose)

from gamedock import installers, runner, runtimes
from gamedock.errors import GameDockError
from gamedock.service import GameService
from gamedock.settings import DEFAULTS, Settings

EXPERIMENTAL = "flatpak:Proton - Experimental"
GE = "flatpak:GE-Proton10-25"
BETA = "native:Proton 9.0 (Beta)"
HOTFIX = "flatpak:Proton Hotfix"  # the 40 KB leftover: listed, never usable
GONE = "flatpak:GE-Proton9-1"  # a default saved while it was installed, removed since
SIZES = [(1100, 740), (1440, 900), (1920, 1080)]


def settle(rounds: int = 6) -> None:
    for _ in range(rounds):
        QApplication.processEvents()


# --- the settings key ------------------------------------------------------------------------------


def test_the_key_exists_empty_by_default(tmp_path):
    assert DEFAULTS["default_runtime_id"] == ""
    assert Settings(tmp_path).get()["default_runtime_id"] == ""


@pytest.mark.parametrize("value", [EXPERIMENTAL, BETA, "native:GE-Proton10-25", ""])
def test_valid_values_are_kept_across_a_new_instance(tmp_path, value):
    Settings(tmp_path).update({"default_runtime_id": value})
    assert Settings(tmp_path).get()["default_runtime_id"] == value
    assert GameService(tmp_path).settings()["default_runtime_id"] == value


@pytest.mark.parametrize("value", [5, None, True, "Proton - Experimental", "steam:Proton", "flatpak:", "flatpak:a\nb",
                                   "flatpak:../x", "native:a/b", "auto"])
def test_wrong_values_are_refused(tmp_path, value):
    with pytest.raises(GameDockError):
        Settings(tmp_path).update({"default_runtime_id": value})


def test_a_stored_wrong_value_reads_as_the_default(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"default_runtime_id": 7}), encoding="utf-8")
    assert Settings(tmp_path).get()["default_runtime_id"] == ""


# --- one resolution ------------------------------------------------------------------------------------


FOUND = [
    {"id": "flatpak:Proton Hotfix", "name": "Proton Hotfix", "available": False},
    {"id": EXPERIMENTAL, "name": "Proton - Experimental", "available": True},
    {"id": BETA, "name": "Proton 9.0 (Beta)", "available": True},
]


def test_pick_auto_follows_the_default_when_it_is_usable():
    assert runtimes.pick(FOUND, "auto")["id"] == EXPERIMENTAL  # no default: today's behaviour
    assert runtimes.pick(FOUND, "auto", default="")["id"] == EXPERIMENTAL
    assert runtimes.pick(FOUND, "auto", default=BETA)["id"] == BETA
    assert runtimes.pick(FOUND, "", default=BETA)["id"] == BETA


def test_pick_keeps_a_games_own_runner():
    assert runtimes.pick(FOUND, EXPERIMENTAL, default=BETA)["id"] == EXPERIMENTAL


def test_pick_falls_back_when_the_default_is_gone_or_unusable():
    assert runtimes.pick(FOUND, "auto", default=GONE)["id"] == EXPERIMENTAL
    assert runtimes.pick(FOUND, "auto", default=HOTFIX)["id"] == EXPERIMENTAL
    assert runtimes.pick([], "auto", default=BETA) is None


def test_resolve_default_reports_a_missing_default():
    assert runtimes.resolve_default(FOUND, "") == {"setting": "", "id": EXPERIMENTAL,
                                                   "name": "Proton - Experimental", "missing": False}
    assert runtimes.resolve_default(FOUND, BETA)["id"] == BETA
    gone = runtimes.resolve_default(FOUND, GONE)
    assert gone == {"setting": GONE, "id": EXPERIMENTAL, "name": "Proton - Experimental", "missing": True}
    assert runtimes.resolve_default(FOUND, HOTFIX)["missing"] is True
    assert runtimes.resolve_default([], "") == {"setting": "", "id": "", "name": "", "missing": False}


# --- the real service over a fixture Steam tree -----------------------------------------------------------


@pytest.fixture
def real(steam_home, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(steam_home))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "/usr/bin/flatpak" if name == "flatpak"
                        else real_which(name, *a, **k))
    monkeypatch.setattr(runner, "session_env", lambda base: dict(base))
    return GameService(tmp_path / "data")


def _game(svc: GameService, tmp_path: Path, name: str = "Factory", **values) -> dict:
    root = tmp_path / "games" / name
    exe = _write(root / f"{name}Game.exe", build_pe(["KERNEL32.dll", "d3d11.dll"]))
    return svc.add_game({"name": name, "exe": str(exe), "prefix_path": str(tmp_path / "prefix" / name), **values})


def _proton(cmd) -> str:
    return next(a for a in cmd.argv if a.endswith("/proton"))


def test_launch_runs_an_auto_game_with_the_settings_default(real, tmp_path):
    game = _game(real, tmp_path)
    assert game["runtime_id"] == "auto"
    assert _proton(real._command(game)).endswith("Proton - Experimental/proton")  # no default yet
    real.update_settings({"default_runtime_id": BETA})
    assert _proton(real._command(real.get_game(game["id"]))).endswith("Proton 9.0 (Beta)/proton")
    real.update_settings({"default_runtime_id": GE})
    assert _proton(real._command(real.get_game(game["id"]))).endswith("GE-Proton10-25/proton")


def test_a_game_with_its_own_runner_keeps_it(real, tmp_path):
    own = _game(real, tmp_path, "Own")
    real.set_game_software(own["id"], runtime_id=EXPERIMENTAL)
    real.update_settings({"default_runtime_id": BETA})
    assert _proton(real._command(real.get_game(own["id"]))).endswith("Proton - Experimental/proton")
    assert real.game_software(own["id"])["runner"]["id"] == EXPERIMENTAL
    # choosing «Por defecto» on its page returns it to the Settings choice
    real.set_game_software(own["id"], runtime_id="auto")
    assert _proton(real._command(real.get_game(own["id"]))).endswith("Proton 9.0 (Beta)/proton")


def test_a_missing_default_falls_back_and_is_reported(real, tmp_path):
    game = _game(real, tmp_path)
    real.data_dir.mkdir(parents=True, exist_ok=True)
    (real.data_dir / "settings.json").write_text(json.dumps({"default_runtime_id": GONE}), encoding="utf-8")
    assert real.settings()["default_runtime_id"] == GONE  # kept: it comes back when Steam installs it again
    assert real.default_runtime() == {"setting": GONE, "id": EXPERIMENTAL, "name": "Proton - Experimental",
                                      "missing": True}
    assert _proton(real._command(game)).endswith("Proton - Experimental/proton")
    real.update_settings({"default_runtime_id": BETA})
    assert real.default_runtime() == {"setting": BETA, "id": BETA, "name": "Proton 9.0 (Beta)", "missing": False}


def test_choosing_a_runner_that_is_not_usable_is_refused(real):
    with pytest.raises(GameDockError):
        real.update_settings({"default_runtime_id": HOTFIX})
    with pytest.raises(GameDockError):
        real.update_settings({"default_runtime_id": GONE})
    assert real.settings()["default_runtime_id"] == ""
    real.update_settings({"default_runtime_id": ""})  # back to the first usable runner: always allowed


def test_saving_other_settings_keeps_a_missing_default(real):
    real.data_dir.mkdir(parents=True, exist_ok=True)
    (real.data_dir / "settings.json").write_text(json.dumps({"default_runtime_id": GONE}), encoding="utf-8")
    real.update_settings({"auto_install": False, "default_runtime_id": GONE})  # unchanged: not refused
    assert real.settings()["default_runtime_id"] == GONE


def test_list_runtimes_puts_the_default_first_and_flags_it(real):
    ids = [r["id"] for r in real.list_runtimes()]
    assert set(ids) >= {EXPERIMENTAL, GE, BETA}
    first = real.list_runtimes()[0]
    assert first["id"] == EXPERIMENTAL and first["default"] is True
    real.update_settings({"default_runtime_id": BETA})
    found = real.list_runtimes()
    assert found[0]["id"] == BETA and found[0]["default"] is True
    assert [r["id"] for r in found if r.get("default")] == [BETA]
    assert sorted(r["id"] for r in found) == sorted(ids)


def test_software_info_follows_the_default(real, tmp_path):
    auto = _game(real, tmp_path, "Auto")
    own = _game(real, tmp_path, "Own")
    real.set_game_software(own["id"], runtime_id=EXPERIMENTAL)
    real.update_settings({"default_runtime_id": BETA})
    info = real.game_software(auto["id"])
    assert info["auto"] is True and info["runner"]["id"] == BETA
    assert info["default"] == {"setting": BETA, "id": BETA, "name": "Proton 9.0 (Beta)", "missing": False}
    inventory = real.software_inventory()
    by_id = {r["id"]: r for r in inventory["runners"]}
    assert by_id[BETA]["default"] is True and by_id[EXPERIMENTAL]["default"] is False
    assert [(g["name"], g["auto"]) for g in by_id[BETA]["games"]] == [("Auto", True)]
    assert [(g["name"], g["auto"]) for g in by_id[EXPERIMENTAL]["games"]] == [("Own", False)]


def test_diagnosis_names_the_default_runner(real, tmp_path):
    game = _game(real, tmp_path)
    real.update_settings({"default_runtime_id": GE})
    runtime = next(c for c in real.diagnose_game(game["id"])["checks"] if c["name"] == "runtime")
    assert runtime["passed"] and runtime["detail"].startswith("GE-Proton10-25")


# --- the installers path ------------------------------------------------------------------------------------


def _two(home: Path) -> list[dict]:
    return [
        {"id": EXPERIMENTAL, "name": "Proton - Experimental", "backend": "native",
         "proton_path": str(home / "A/proton"), "runtime_path": "", "steam_root": str(home), "available": True},
        {"id": BETA, "name": "Proton 9.0 (Beta)", "backend": "native",
         "proton_path": str(home / "B/proton"), "runtime_path": "", "steam_root": str(home), "available": True},
    ]


def _installer_game(tmp_path: Path, runtime_id: str = "auto") -> dict:
    return {"id": "g1", "name": "Setup", "exe": str(tmp_path / "setup.exe"), "working_dir": str(tmp_path),
            "platform": "windows", "prefix_path": str(tmp_path / "pfx"), "userdata_path": str(tmp_path / "ud"),
            "writable_game_dir": False, "app_id": "", "runtime_id": runtime_id, "args": [], "engine": "generic"}


def _run_setup(proton: installers.ProtonRunner, tmp_path: Path, runtime_id: str = "auto") -> list[str]:
    seen: list[list[str]] = []

    def execute(cmd, **_kwargs) -> int:
        seen.append(list(cmd.argv))
        return 0

    proton._execute = execute
    proton.run_windows(_installer_game(tmp_path, runtime_id), str(tmp_path / "setup.exe"), [],
                       state_dir=tmp_path / "state", log_path=tmp_path / "state" / "setup.log")
    return seen[0]


def test_installers_follow_an_injected_default(tmp_path):
    home = tmp_path / "h"
    proton = installers.ProtonRunner(home=home, discover=lambda: _two(home), flatpak_bin=None, base_env={},
                                     default_runtime=lambda: BETA)
    assert proton.runtime_for(_installer_game(tmp_path))["id"] == BETA
    assert proton.runtime_for(_installer_game(tmp_path, EXPERIMENTAL))["id"] == EXPERIMENTAL
    argv = _run_setup(proton, tmp_path)
    assert str(home / "B/proton") in argv


def test_a_runner_built_without_a_default_runs_auto_with_the_first_usable(tmp_path):
    home = tmp_path / "h"
    proton = installers.ProtonRunner(home=home, discover=lambda: _two(home), flatpak_bin=None, base_env={})
    assert proton.runtime_for(_installer_game(tmp_path))["id"] == EXPERIMENTAL


def test_installs_follow_the_default_saved_in_the_apps_data_dir(real, tmp_path):
    """Parent's review of #13: the installers read Settings from the data dir of the app's GameService (a
    --data-dir run, a probe over a copy), never from the default data dir's settings.json."""
    from gamedock.install_pipeline import InstallService

    real.update_settings({"default_runtime_id": BETA})
    Settings(Path.home() / ".local/share/gamedock").update({"default_runtime_id": GE})  # the default data dir
    installs = InstallService(real.data_dir, real, None)
    assert installs.runner.runtime_for(_installer_game(tmp_path))["id"] == BETA
    real.update_settings({"default_runtime_id": EXPERIMENTAL})
    assert installs.runner.runtime_for(_installer_game(tmp_path))["id"] == EXPERIMENTAL  # read at each install


# --- the UI on the real service ------------------------------------------------------------------------------


@pytest.fixture
def window(real, tmp_path, qtbot):
    from gamedock.ui.window import MainWindow

    made = []

    def build(language: str = "es", size=(1440, 900)):
        win = MainWindow(real, language)
        win.catalog_service_factory = lambda: None
        qtbot.addWidget(win)
        win.resize(*size)
        win.show()
        qtbot.waitExposed(win)
        qtbot.waitUntil(lambda: bool(win._games) and win._runtimes_loaded, timeout=8000)
        settle()
        made.append(win)
        return win

    yield build
    for win in made:
        if shiboken6.isValid(win):
            win.close()
            qtbot.waitUntil(lambda w=win: not shiboken6.isValid(w) or not w.isVisible(), timeout=8000)


def _open_settings(qtbot, win):
    win.open_settings()
    qtbot.waitUntil(lambda: _dialog(win) is not None, timeout=5000)
    dialog = _dialog(win)
    combo = dialog.findChild(QComboBox, "setting_default_runtime_id")
    assert combo is not None
    dialog.tabs["system"].click()  # «Proton por defecto» lives beside the runners in Sistema
    qtbot.waitUntil(lambda: combo.count() > 0 and combo.isEnabled() and dialog._default_ready(), timeout=8000)
    settle()
    return dialog, combo


def _dialog(win):
    from gamedock.ui.settings_dialog import SettingsDialog

    found = [d for d in win.findChildren(SettingsDialog) if d.objectName() == "settingsDialog"]
    return found[0] if found else None


def _choose(qtbot, combo: QComboBox, value: str) -> None:
    index = combo.findData(value)
    assert index >= 0, value
    combo.setCurrentIndex(index)
    combo.activated.emit(index)


def _open_page(qtbot, win, name: str):
    from gamedock.ui import covers

    grid = win.findChild(QListWidget, "gameList")
    row = next(r for r in range(grid.count())
               if win._games.get(grid.item(r).data(covers.KEY_ROLE), {}).get("name") == name)
    grid.setCurrentRow(row)
    settle()
    qtbot.mouseClick(win.findChild(QPushButton, "detailsToggle"), Qt.MouseButton.LeftButton)
    settle()
    assert win.game_page_shown()
    section = win.game_page.software
    qtbot.waitUntil(lambda: section.info is not None and section.isVisible(), timeout=8000)
    qtbot.waitUntil(lambda: not section.tasks.is_busy("read"), timeout=8000)
    settle()
    return win.game_page, section


def test_settings_lists_the_usable_runners_and_saves_the_choice(real, tmp_path, window, qtbot):
    _game(real, tmp_path)
    win = window()
    dialog, combo = _open_settings(qtbot, win)
    ids = [combo.itemData(i) for i in range(combo.count())]
    assert ids == [EXPERIMENTAL, GE, BETA]  # usable only: the Hotfix leftover is not a choice
    assert combo.currentData() == EXPERIMENTAL  # nothing saved: the first usable runner applies
    assert combo.accessibleName() == "Proton por defecto"
    texts = [w.text() for w in dialog.findChildren(QLabel) if w.isVisible()]
    assert "Proton por defecto" in texts
    assert dialog.default_note.isHidden()  # no fallback to report
    _choose(qtbot, combo, BETA)
    qtbot.waitUntil(lambda: real.settings()["default_runtime_id"] == BETA, timeout=5000)
    assert GameService(real.data_dir).settings()["default_runtime_id"] == BETA  # kept across restarts


def test_settings_says_in_one_line_when_the_saved_default_is_gone(real, tmp_path, window, qtbot):
    _game(real, tmp_path)
    real.data_dir.mkdir(parents=True, exist_ok=True)
    (real.data_dir / "settings.json").write_text(json.dumps({"default_runtime_id": GONE}), encoding="utf-8")
    win = window()
    dialog, combo = _open_settings(qtbot, win)
    assert combo.currentData() == EXPERIMENTAL
    assert not dialog.default_note.isHidden()
    assert dialog.default_note.text() == "GE-Proton9-1 ya no está instalado; se usa Proton - Experimental."
    assert "\n" not in dialog.default_note.text()


def test_the_game_section_reads_por_defecto_and_names_the_runner(real, tmp_path, window, qtbot):
    game = _game(real, tmp_path)
    win = window()
    _page, section = _open_page(qtbot, win, game["name"])
    combo = section.runner_combo
    assert combo.itemText(0) == "Por defecto" and combo.currentData() == "auto"
    assert section.layers_label.text().startswith("Proton - Experimental · Wine 11.0")
    _choose(qtbot, combo, BETA)  # made individual on its page
    qtbot.waitUntil(lambda: real.get_game(game["id"])["runtime_id"] == BETA, timeout=5000)
    qtbot.waitUntil(lambda: not section.tasks.is_busy("save") and not section.tasks.is_busy("read"), timeout=5000)
    settle()
    assert section.runner_combo.currentData() == BETA
    _choose(qtbot, section.runner_combo, "auto")  # «Por defecto» returns it to Settings
    qtbot.waitUntil(lambda: real.get_game(game["id"])["runtime_id"] == "auto", timeout=5000)


def test_changing_settings_updates_the_page_facts_and_software(real, tmp_path, window, qtbot):
    game = _game(real, tmp_path)
    win = window()
    page, section = _open_page(qtbot, win, game["name"])
    assert page.runtime_text() == "Proton - Experimental"
    _dialog_, combo = _open_settings(qtbot, win)
    _choose(qtbot, combo, BETA)
    qtbot.waitUntil(lambda: page.runtime_text() == "Proton 9.0 (Beta)", timeout=8000)
    qtbot.waitUntil(lambda: section.layers_label.text().startswith("Proton 9.0 (Beta) · Wine 9.0"), timeout=8000)
    assert section.runner_combo.currentData() == "auto"
    assert "Proton 9.0 (Beta)" in win._facts_text(real.get_game(game["id"]))
    assert "Proton 9.0 (Beta)" in win.facts.text()
    _dialog_.accept()
    settle()
    win.show_software()
    sw = win.software_page
    qtbot.waitUntil(lambda: sw.inventory is not None and not sw.tasks.is_busy("inventory"), timeout=8000)
    settle()
    beta_row = sw.findChild(QWidget, f"runnerRow:{BETA}")
    assert beta_row is not None
    captions = [w.text() for w in beta_row.findChildren(QLabel)]
    assert any("Por defecto" in c for c in captions), captions
    exp_row = sw.findChild(QWidget, f"runnerRow:{EXPERIMENTAL}")
    assert not any("Por defecto" in w.text() for w in exp_row.findChildren(QLabel))
    games = [w.text() for w in sw.findChildren(QLabel, "runnerCell:games")]
    assert "Factory" in games  # follows the default: no mark (the row says «Por defecto»)


def test_an_open_software_page_follows_a_settings_change(real, tmp_path, window, qtbot):
    _game(real, tmp_path)
    win = window()
    win.show_software()
    sw = win.software_page
    qtbot.waitUntil(lambda: sw.inventory is not None and not sw.tasks.is_busy("inventory"), timeout=8000)
    _dialog_, combo = _open_settings(qtbot, win)
    _choose(qtbot, combo, GE)
    qtbot.waitUntil(lambda: any(r.get("default") and r["id"] == GE for r in (sw.inventory or {}).get("runners", [])),
                    timeout=8000)


def test_english_parity(real, tmp_path, window, qtbot):
    game = _game(real, tmp_path)
    win = window("en")
    _page, section = _open_page(qtbot, win, game["name"])
    assert section.runner_combo.itemText(0) == "Default"
    dialog, combo = _open_settings(qtbot, win)
    assert combo.accessibleName() == "Default Proton"
    from gamedock.ui import software_strings, strings

    assert set(strings.STRINGS["es"]) == set(strings.STRINGS["en"])
    assert set(software_strings.STRINGS["es"]) == set(software_strings.STRINGS["en"])
    assert software_strings.STRINGS["en"]["where.default"] == "Default"
    assert strings.STRINGS["en"]["settings.default_runtime.missing"].format(
        name="GE-Proton9-1", used="Proton - Experimental") == "GE-Proton9-1 is no longer installed; using Proton - Experimental."


# --- fit: 1100x740, 1440x900, 1920x1080, both languages ------------------------------------------------------


def _field_width(combo: QComboBox) -> int:
    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    return combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                        QStyle.SubControl.SC_ComboBoxEditField, combo).width()


def _cut(widgets) -> list[str]:
    from gamedock.ui.widgets import ElideLabel

    problems = []
    for label in widgets:
        if not label.isVisible() or not label.text() or isinstance(label, ElideLabel):
            continue  # an ElideLabel ends long paths in an ellipsis on purpose
        if label.wordWrap():
            if label.heightForWidth(label.width()) > label.height() + 1:
                problems.append(f"{label.objectName() or label.text()[:24]} clipped")
        elif label.fontMetrics().horizontalAdvance(label.text()) > label.width() + 1:
            problems.append(f"{label.objectName() or label.text()[:24]} cut: '{label.text()}'")
    return problems


@pytest.mark.parametrize("language", ["es", "en"])
@pytest.mark.parametrize("size", SIZES, ids=[f"{w}x{h}" for w, h in SIZES])
def test_everything_fits(real, tmp_path, window, qtbot, size, language):
    game = _game(real, tmp_path)
    real.data_dir.mkdir(parents=True, exist_ok=True)
    (real.data_dir / "settings.json").write_text(json.dumps({"default_runtime_id": GONE}), encoding="utf-8")
    win = window(language, size)
    _page, section = _open_page(qtbot, win, game["name"])
    problems = []
    combo = section.runner_combo
    if combo.fontMetrics().horizontalAdvance(combo.currentText()) > _field_width(combo):
        problems.append(f"runner choice cuts '{combo.currentText()}'")
    problems += _cut(section.findChildren(QLabel))
    dialog, default = _open_settings(qtbot, win)
    for i in range(default.count()):  # every runner name fits the closed field
        if default.fontMetrics().horizontalAdvance(default.itemText(i)) > _field_width(default):
            problems.append(f"default choice cuts '{default.itemText(i)}'")
    assert not dialog.default_note.isHidden()
    problems += _cut([w for w in dialog.findChildren(QLabel) if w.window() is dialog])
    note = dialog.default_note
    if note.mapTo(dialog, note.rect().bottomRight()).x() > dialog.width():
        problems.append("fallback line leaves the dialog")
    lines = (note.heightForWidth(note.width()) - 12) / note.fontMetrics().lineSpacing()
    if lines > 1.5:  # «Settings says so in one line»: no wrapped runner name
        problems.append(f"fallback line wraps into {lines:.1f} lines")
    assert not problems, problems


def test_the_edit_dialog_and_the_help_say_por_defecto(qtbot):
    """Parent's review of #13: the rename reached the game section, not the edit dialog or the help text."""
    from gamedock.ui.dialogs import GameDialog
    from gamedock.ui.strings import Translator

    runners = [{"id": EXPERIMENTAL, "name": "Proton - Experimental", "backend": "flatpak", "available": True}]
    for language, label, settings_word in (("es", "Por defecto", "Ajustes"), ("en", "Default", "Settings")):
        tr = Translator(language)
        dialog = GameDialog(tr, runners, lambda _values: None)
        qtbot.addWidget(dialog)
        assert dialog.runtime_input.itemText(0) == label
        assert dialog.runtime_input.itemData(0) == "auto"
        body = tr("help.proton.body")
        assert settings_word in body and "Autom" not in body


def test_the_software_page_marks_only_games_with_their_own_runner(real, tmp_path, window, qtbot):
    """Parent's review of #13: «Satisfactory (local) (por defecto)» was cut at 1440 px. The default runner's row
    already says «Por defecto», so games that follow it carry no mark and a game's own runner reads «(propio)»."""
    _game(real, tmp_path, "Factory")
    tower = _game(real, tmp_path, "Tower")
    real.set_game_software(tower["id"], runtime_id=BETA)
    win = window()
    win.show_software()
    sw = win.software_page
    qtbot.waitUntil(lambda: sw.inventory is not None and not sw.tasks.is_busy("inventory"), timeout=8000)
    settle()
    games = [w.text() for w in sw.findChildren(QLabel, "runnerCell:games")]
    assert "Factory" in games and "Tower (propio)" in games, games
    assert not any("por defecto" in g for g in games), games

