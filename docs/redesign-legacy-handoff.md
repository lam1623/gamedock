# Handoff: #9 remove the legacy page-level catalog panel

Branch `chore/9-remove-legacy-catalog-panel`, base `cc47f79` (main `2aa032c` plus the brief).
Brief: `docs/evidence/2026-11-10-redesign/legacy-brief.md`.

## Milestone 1: inventory of what the old panel's tests pin

Every test that constructs the old panel of `ui/catalog.py` (directly, or through `MainWindow` with a catalog fake
that lacks `search_games`, which is the fallback in `ui/window.py`). One line each: the test, what
it pins, and the test on the new path (catalog workspace `ui/catalog_games.py`, Descargas
`ui/downloads_view.py`, `InstallService`) that already pins it, "none", or "dropped" with the
reason. "none" rows are the work of milestone 2.

### `tests/test_catalog_ui.py` (20 tests, every one through the old panel or its fallback)

| # | Old test | Pins | New path |
|---|----------|------|----------|
| 1 | `test_catalog_strings_are_complete_and_free_of_dashes_and_arrows` | ES/EN key parity, no dashes or arrows, `CatalogText` English and fallback | `test_redesign_ui::test_strings_tables_have_identical_keys_and_no_dashes_or_arrows[catalog_strings]` (parity, dashes, arrows); the `CatalogText` en/fallback lookup: none |
| 2 | `test_library_stays_first_and_catalog_is_built_lazily` | library opens first; no catalog service built (no network) at startup | none (the only other startup check, `test_visual_ui::test_no_artwork_before_catalog_opens`, uses the old fake) |
| 3 | `test_navigation_switches_views_and_hides_library_only_controls` | catalog nav shows the catalog, hides library-only controls, panel built once | `test_redesign_ui::test_navigation_between_library_catalog_and_downloads` (views and title); built once and hidden library controls: none |
| 4 | `test_library_reload_and_polling_keep_the_reader_in_catalog` | `reload()` and `poll_status_now()` never pull the reader out of the catalog | none |
| 5 | `test_catalog_unavailable_is_reported_in_place` | a factory that raises shows `catalogUnavailableLabel` in the catalog page; library still works | none outside this file (the test is window-level: it never builds a panel) |
| 6 | `test_status_line_uses_returned_counts_and_source_host` | old status label with the source host and indexed count; backend calls off the GUI thread | counts: `test_redesign_ui::test_catalog_grid_fills_from_search_games_and_loads_the_next_page` ("30 juegos"); off-GUI-thread: none for the workspace |
| 7 | `test_search_is_cached_server_side_and_paginates` | pages of 80 with "Más", search narrows, empty label | `test_redesign_ui::test_catalog_grid_fills_from_search_games_and_loads_the_next_page`, `test_catalog_search_is_debounced_and_counts_games` |
| 8 | `test_selecting_loads_details_and_offers_download_or_manual_link` | details load on selection; automatic link enables download, manual enables open link | `test_redesign_ui::test_game_page_shows_versions_and_the_recommended_source`, `test_manual_only_version_says_so_and_another_version_installs` |
| 9 | `test_open_link_happens_only_on_explicit_click` | the browser opens only on a click on the open-link button | `test_redesign_ui::test_game_page_shows_versions_and_the_recommended_source` (`open_url` records only after the click) |
| 10 | `test_stale_details_never_replace_the_current_selection` | a slow details answer for a game the reader left never overwrites the current one | none |
| 11 | `test_details_error_is_visible_and_retry_works` | details error shown with error tone; a retry button reloads | error shown: none; retry button: dropped (the workspace has no retry control: reopening the game page reloads it) |
| 12 | `test_scan_reports_progress_and_cancels` | Escanear shows sitemap progress; the same button stops it; partial index said | progress: none; the stop button: dropped (the workspace refresh is incremental and has no stop control; closing cancels it, pinned by row 19) |
| 13 | `test_completed_scan_shows_source_errors_and_refreshes` | source errors of a finished scan are shown; stats re-read | none |
| 14 | `test_download_shows_real_bytes_and_cancel_works_while_busy` | real bytes, no duplicate download, cancel acts while other work is busy | `test_redesign_ui::test_download_stage_line_shows_sizes_speed_and_time_left`, `test_cancel_stops_a_running_install`; `test_install_pipeline::test_cancel_mid_download_then_resume_downloads_again` |
| 15 | `test_download_failure_is_shown_and_controls_recover` | a failed download shows its error and the controls come back | `test_redesign_ui::test_failed_install_offers_reparar_which_calls_repair_sandbox` (error line, Reintentar) |
| 16 | `test_download_extract_and_installer_notice` | extraction lists executables; choosing setup.exe warns it is an installer | `test_install_pipeline::test_installers_and_helpers_are_never_offered_as_the_game`, `test_ambiguous_executable_waits_for_a_choice_in_auto_mode`, `test_redesign_ui::test_choice_dialog_resumes_with_the_chosen_path`; the notice widget itself: dropped (the pipeline never offers an installer as the game) |
| 17 | `test_persisted_jobs_load_with_truthful_states` | persisted jobs load with their states; ended jobs offer no cancel | `test_redesign_ui::test_persisted_installs_load_when_descargas_opens` |
| 18 | `test_register_emits_game_added_and_library_selects_it` | registering selects the game in the library, nothing prepared or run | `test_redesign_ui::test_instalar_drives_an_install_to_listo_with_rows_updating` (library refresh), `test_install_pipeline::test_nothing_downloaded_runs_without_a_click`; manual Registrar: dropped (registration is a pipeline stage now) |
| 19 | `test_window_close_cancels_catalog_work_and_waits_for_threads` | closing cancels owned catalog work and waits for its threads | `test_catalog_review_regressions::test_real_main_window_close_is_prompt_over_trickled_download_and_details` (real workspace), `test_redesign_ui::test_closing_with_an_install_running_exits_promptly` |
| 20 | `test_cancel_all_sets_every_owned_operation` | `cancel_all` cancels download and scan | same as row 19 (the real-window test checks the job ends `cancelled`) |

### `tests/test_visual_ui.py` (tests that build the old panel)

| # | Old test | Pins | New path |
|---|----------|------|----------|
| 21 | `test_downloads_destination_shows_the_same_catalog_panel` | Descargas nav shows the same panel's downloads page; accessible `setChecked` navigation | views: `test_redesign_ui::test_navigation_between_library_catalog_and_downloads`; `setChecked` without a click: none |
| 22 | `test_no_artwork_before_catalog_opens` | no catalog service and no art before the catalog opens | none (same as row 2; the test itself never builds a panel but uses the old fake) |
| 23 | `test_visible_cards_get_cover_art_in_bounded_batches` | art only for visible cards, batches and parallelism bounded, off the GUI thread | `test_redesign_ui::test_missing_covers_request_art_for_visible_cards_only_bounded` |
| 24 | `test_selected_entry_shows_cover_gallery_and_description` | the selection shows cover, screenshots, description | `test_redesign_ui::test_game_page_shows_versions_and_the_recommended_source` (hero, screenshots), `test_screenshot_opens_a_larger_view` |
| 25 | `test_selected_image_failure_keeps_mirrors_and_download` | an art failure keeps the links and the download button | none |
| 26 | `test_stale_gallery_never_replaces_the_current_selection` | late art for a left game never replaces the current one | none (covered with row 10) |
| 27 | `test_new_search_drops_stale_card_art` | late card art after a new search never lands on another card | none |
| 28 | `test_old_catalog_without_artwork_keeps_placeholders` | a catalog without the art API keeps placeholders | `test_redesign_ui::test_game_art_not_implemented_degrades_quietly`, `test_cards_without_art_draw_a_typographic_cover_not_a_glyph` |
| 29 | `test_catalog_controls_fit_at_target_sizes[3]` | catalog controls inside and apart at 1100/1440/1920 | `test_redesign_ui::test_game_page_never_scrolls_sideways_and_keeps_the_versions_visible[3]` |
| 30 | `test_downloads_page_shows_state_bytes_and_progress` | job rows show state, bytes and progress fraction; failed with archive offers extraction | `test_redesign_ui::test_download_stage_line_shows_sizes_speed_and_time_left`; extraction retry: rows 34-37 |
| 31 | `test_active_download_is_unmistakable_from_the_catalog` | sidebar badge counts the transfer and clears after cancel | `test_redesign_ui::test_instalar_drives_an_install_to_listo_with_rows_updating` (badge shown then hidden), `test_cancel_stops_a_running_install` |
| 32 | `test_downloads_controls_fit_at_target_sizes[3]` | Descargas controls inside and apart at three sizes | none |
| 33 | `test_photo_work_never_blocks_cancel_or_extraction_retry` | pending art never blocks Cancel or the extraction retry | none |
| 34 | `test_close_is_prompt_while_artwork_is_in_flight` | closing is prompt while art is in flight and cancels it | none (row 19 covers details and downloads in flight, not art) |

### `tests/test_catalog_review_regressions.py` (panel-driven parts)

| # | Old test | Pins | New path |
|---|----------|------|----------|
| 35 | `select_entry` helper (the old row role) | nothing: unused helper | dropped (no caller) |
| 36 | `test_ui_retries_extraction_after_a_real_cancel_and_after_reopening` | a real cancel during extraction keeps the archive, writes no tree, offers the retry; after reopening the app the retry extracts to ready | none (`test_install_pipeline::test_restart_mid_stage_...` crashes before `extract` runs, not during it, and has no Qt) |
| 37 | `test_ui_retries_extraction_after_a_recoverable_failure` | a transient "no space" extraction failure keeps the archive and the retry extracts | none |
| 38 | `test_ui_never_offers_extraction_for_a_failed_download_without_an_archive` | a failed download with no archive is never extracted | none |
| 39 | `test_crash_after_publication_is_recovered_by_a_ui_retry_without_redownloading` | a crash between publishing the tree and the durable ready state is recovered by a retry that adopts the same tree (same inode), keeps the archive, registers the game | none |

`test_redesign_ui::test_legacy_catalog_service_keeps_the_page_level_panel` also builds the old panel
(through `test_catalog_ui.FakeCatalog`); it pins the fallback this issue removes (see milestone 3).

The CAT-R4 service-level tests (`test_a_replaced_published_tree_is_never_adopted` and the next two)
and CAT-R2 (`test_real_main_window_close_is_prompt_over_trickled_download_and_details`, already on
the workspace) do not use the panel and stay as they are.

## Milestone 2: the "none" rows, now pinned on the new path

Real services and real Qt (`tests/test_workspace_install_retries.py`, the real `MainWindow`, Descargas
rows and their buttons, the real `InstallService`, `CatalogService` and `GameService` over a
127.0.0.1 server; preparation and shortcuts are the `test_install_pipeline.Env` stubs):

| Row | New test | What it pins |
|-----|----------|--------------|
| 36 | `test_extraction_retry_after_a_real_cancel_and_after_reopening_the_app` | Cancelar during the real extraction leaves the install `cancelled` at `extracting`, the job `cancelled` with its archive and no tree, Reintentar shown; after closing the window and building new services and a new window over the same data, Reintentar extracts to Listo; one download in total |
| 37 | `test_extraction_retry_after_a_recoverable_failure` | a transient "no space" at the extraction preflight fails the install at `extracting` and keeps the archive; Reintentar extracts to Listo; one download |
| 38 | `test_a_failed_download_without_an_archive_is_never_extracted` | a download that fails (HTML instead of the file) leaves no archive and resumes at `downloading`; Reintentar downloads again and the extractor only ever sees a job whose archive exists |
| 38 | `test_a_failed_extraction_whose_archive_is_gone_downloads_again` | a failed extraction whose archive was deleted is never handed to the extractor again: Reintentar downloads a new archive |
| 39 | `test_a_crash_after_publication_is_recovered_by_reintentar_without_downloading` | a child process runs the real pipeline and dies right after the tree is published (before the ready row); the reopened app shows the install failed as interrupted at `extracting`; Reintentar adopts the same tree (same inode), keeps archive and checksum, registers the game, no second download |

All five pass on the base commit: the new path already had the behaviour (#5), so there was no RED
and no fix. To show they are not vacuous I ran them over a mutated copy of `src/` (outside the
tree): `_archive_ok` always False fails all five; Reintentar hidden for `cancelled` fails the first;
the extracting rewind removed fails the archive-gone test; adoption removed from
`CatalogService.extract` fails the crash test.

Fakes (`tests/test_workspace_parity.py`, the `harness` of `test_redesign_ui`):

| Row | New test |
|-----|----------|
| 1 | `test_catalog_text_speaks_english_and_falls_back_to_spanish` |
| 2, 22 | `test_library_opens_first_and_the_catalog_is_built_only_when_opened` |
| 3 | `test_catalog_hides_library_controls_and_the_workspace_is_built_once` |
| 4 | `test_library_reload_and_polling_keep_the_reader_in_the_catalog` (also on an open game page) |
| 5 | `test_catalog_unavailable_is_reported_in_place` (moved; window-level) |
| 6 | `test_workspace_backend_calls_run_off_the_gui_thread` |
| 10, 26 | `test_a_late_game_page_never_replaces_the_one_the_reader_opened` (details and hero art; fails when the key guards are removed) |
| 11 | `test_a_game_page_error_is_shown_on_the_page` |
| 12 | `test_refresh_shows_progress_then_searches_again` |
| 13 | `test_refresh_source_errors_stay_visible_after_the_new_search` (strict xfail, see Findings) |
| 21 | `test_accessible_navigation_reaches_descargas_and_back_without_a_click` |
| 25 | `test_a_page_art_failure_keeps_the_source_and_instalar` |
| 27 | `test_a_new_search_drops_late_card_art` |
| 32 | `test_descargas_controls_fit_at_target_sizes[3]` |
| 33 | `test_pending_art_never_blocks_cancel_or_reintentar` |
| 34 | `test_close_is_prompt_while_art_is_in_flight` |

### Findings

- Row 13: when a catalog refresh ends with source errors, the workspace shows
  "N sitemaps fallaron: ..." and then starts a search whose result calls `self.message.hide()`
  (`ui/catalog_games.py`, `CatalogWorkspace._on_results`), so the message disappears within
  milliseconds. The old panel kept it. The test is a strict xfail because the fix is in
  `ui/catalog_games.py`, which this child does not own (request below).
