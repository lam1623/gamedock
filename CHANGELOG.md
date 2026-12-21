# Changelog

All notable changes to GameDock. Versions follow the `v<version>` tags; the Linux packages of each tag are
published on the [GitHub releases](https://github.com/lam1623/gamedock/releases).

## [0.1.1] - 2026-12-20

### Fixed

- Catalog refresh failed with «XML no válido: XML or text declaration not at start of entity» because
  repack-games.com now prints whitespace before the XML declaration of its sitemaps. GameDock reads them again;
  sitemaps with a DTD or entities are still refused
  ([#22](https://gitlab.arclightcraft.com/lino/gamedock/-/work_items/22)).

## [0.1.0] - 2026-12-17

First release: the native Linux game library, the searchable repack-games.com catalog, selected downloads,
archive extraction, isolated Proton preparation, desktop launchers, and `.deb`, `.rpm` and Arch packages.

[0.1.1]: https://github.com/lam1623/gamedock/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/lam1623/gamedock/releases/tag/v0.1.0
