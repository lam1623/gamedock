"""#8: "Recomendada" is the newest version whose source installs by itself (CatalogService.recommend_version).

Pages are served by a local http.server (test_catalog's site fixtures); no public host is contacted and
nothing is downloaded: only the version pages themselves are read.
"""
# ruff: noqa: F811  (fixtures re-exported from test_catalog are used as arguments)
from __future__ import annotations

import inspect
import threading

import pytest
from fakes_redesign import FakeCatalog
from test_catalog import (  # noqa: F401  (fixtures are re-exported on purpose)
    allow_loopback,
    make_service,
    site_factory,
)
from test_catalog_games import article, details_site

from gamedock import catalog
from gamedock.catalog import CatalogService
from gamedock.errors import GameDockError

MANUAL = ("https://gofile.io/d/manual", "Download Here")
PIXELDRAIN = ("https://pixeldrain.com/u/abcd1234", "Pixeldrain")
MEDIAFIRE = ("https://www.mediafire.com/file/x/Game.zip/file", "MediaFire")


def quest_site(site_factory, kinds: list):
    """One game, "Tiny Quest", whose versions v1.<n> (newest last in ``kinds``) carry the given links."""
    pages = {f"tiny-quest-v1-{n}-free-download": article(*links) for n, links in enumerate(kinds)}
    return details_site(site_factory, pages)


def page_hits(site) -> list[str]:
    return [hit.split("?")[0] for hit in site.hits if hit.startswith("/tiny-quest-")]


def synced(tmp_path, site) -> CatalogService:
    svc = make_service(tmp_path, site)
    svc.sync_index()
    return svc


def test_recommend_version_signature_matches_the_fake():
    real = inspect.signature(CatalogService.recommend_version)
    assert list(real.parameters) == ["self", "key", "cancel"]
    assert real.parameters["cancel"].kind is inspect.Parameter.KEYWORD_ONLY
    assert real.parameters["cancel"].default is None
    assert inspect.signature(FakeCatalog.recommend_version) == real


def test_newest_manual_only_walks_to_the_newest_automatic_version(tmp_path, site_factory):
    # v1.4 (newest) and v1.3 are manual-only, v1.2 has Pixeldrain: v1.2 is recommended, v1.1 is never read
    site = quest_site(site_factory, [[PIXELDRAIN], [MEDIAFIRE], [PIXELDRAIN, MANUAL], [MANUAL], [MANUAL]])
    svc = synced(tmp_path, site)
    labels = [v["label"] for v in svc.get_game("tinyquest")["versions"]]
    assert labels == ["v1.4", "v1.3", "v1.2", "v1.1", "v1.0"]
    result = svc.recommend_version("tinyquest")
    page = result["page"]
    v2 = page["versions"][2]
    assert result["key"] == "tinyquest" and page["key"] == "tinyquest"
    assert result["entry_id"] == v2["entry_id"] and result["link"] == PIXELDRAIN[0]
    assert result["checked"] == 3 and result["loaded"] == 3
    assert [v["details_loaded"] for v in page["versions"]] == [True, True, True, False, False]
    assert page_hits(site) == ["/tiny-quest-v1-4-free-download/", "/tiny-quest-v1-3-free-download/",
                               "/tiny-quest-v1-2-free-download/"]
    assert not any(hit.startswith("/u/") or "/file/" in hit for hit in site.hits)  # nothing downloaded


def test_the_newest_automatic_version_is_recommended_without_reading_more(tmp_path, site_factory):
    site = quest_site(site_factory, [[MANUAL], [MEDIAFIRE, MANUAL]])
    svc = synced(tmp_path, site)
    svc.game_details("tinyquest")  # the page already loaded the newest version
    before = len(site.hits)
    result = svc.recommend_version("tinyquest")
    assert result["entry_id"] == result["page"]["versions"][0]["entry_id"]
    assert result["link"] == MEDIAFIRE[0] and result["checked"] == 1 and result["loaded"] == 0
    assert len(site.hits) == before  # cached pages are not read again


def test_at_most_five_pages_beyond_the_newest_are_read_per_call(tmp_path, site_factory):
    # v1.7 (newest) and the five below it are manual-only; v1.1 would be automatic but is beyond the bound
    site = quest_site(site_factory, [[PIXELDRAIN], [PIXELDRAIN]] + [[MANUAL]] * 6)
    svc = synced(tmp_path, site)
    result = svc.recommend_version("tinyquest")
    assert result["entry_id"] == "" and result["link"] == ""
    assert result["checked"] == 6 and result["loaded"] == 6
    assert len(page_hits(site)) == 6 == 1 + catalog.RECOMMEND_PAGES
    assert "/tiny-quest-v1-1-free-download/" not in page_hits(site)
    assert [v["details_loaded"] for v in result["page"]["versions"]] == [True] * 6 + [False] * 2


def test_already_loaded_manual_pages_cost_no_read_and_do_not_use_the_bound(tmp_path, site_factory):
    site = quest_site(site_factory, [[PIXELDRAIN]] + [[MANUAL]] * 7)
    svc = synced(tmp_path, site)
    versions = svc.get_game("tinyquest")["versions"]
    for version in versions[:3]:  # opened earlier: v1.7, v1.6, v1.5 are cached
        svc.game_details("tinyquest", version["entry_id"])
    before = len(page_hits(site))
    result = svc.recommend_version("tinyquest")
    assert result["entry_id"] == versions[7]["entry_id"]  # v1.0, reached with five reads
    assert result["checked"] == 8 and result["loaded"] == 5
    assert len(page_hits(site)) - before == 5


def test_no_automatic_version_anywhere_returns_no_recommendation(tmp_path, site_factory):
    site = quest_site(site_factory, [[MANUAL], [], [MANUAL]])
    svc = synced(tmp_path, site)
    result = svc.recommend_version("tinyquest")
    assert result["entry_id"] == "" and result["link"] == ""
    assert result["checked"] == 3 and result["loaded"] == 3


def test_recommend_version_is_cancellable_before_and_between_pages(tmp_path, site_factory, monkeypatch):
    site = quest_site(site_factory, [[PIXELDRAIN], [MANUAL], [MANUAL]])
    svc = synced(tmp_path, site)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GameDockError, match="Cancelado"):
        svc.recommend_version("tinyquest", cancel=cancel)
    assert page_hits(site) == []
    cancel = threading.Event()
    real = CatalogService.details

    def details_then_cancel(self, entry_id, cancel=None):
        page = real(self, entry_id, cancel)
        cancel.set()  # the user left the page while the first one was read
        return page

    monkeypatch.setattr(CatalogService, "details", details_then_cancel)
    with pytest.raises(GameDockError, match="Cancelado"):
        svc.recommend_version("tinyquest", cancel=cancel)
    assert page_hits(site) == ["/tiny-quest-v1-2-free-download/"]


def test_a_page_whose_heading_moves_it_away_is_not_recommended(tmp_path, site_factory):
    site = details_site(site_factory, {
        "tiny-quest-v1-0-free-download": article(MEDIAFIRE),
        "tiny-quest-v1-1-free-download": article(PIXELDRAIN, heading="Other Game Free Download (v9.0)"),
        "tiny-quest-v1-2-free-download": article(MANUAL),
    })
    svc = synced(tmp_path, site)
    result = svc.recommend_version("tinyquest")
    labels = [v["label"] for v in result["page"]["versions"]]
    assert labels == ["v1.2", "v1.0"]  # v1.1 now belongs to Other Game
    assert result["entry_id"] == result["page"]["versions"][1]["entry_id"] and result["link"] == MEDIAFIRE[0]
    assert result["checked"] == 2 and result["loaded"] == 3


def test_unknown_games_are_refused(tmp_path):
    svc = CatalogService(tmp_path / "data")
    for bad in ("", None, "Not A Key", "nosuchgame"):
        with pytest.raises(GameDockError):
            svc.recommend_version(bad)
