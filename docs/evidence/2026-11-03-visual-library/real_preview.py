"""Build a visual preview using SQLite snapshots and actual selected-page source artwork.

Copies metadata only; no game payload, prefix or save is copied, moved or executed.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from gamedock.catalog import CatalogService
from gamedock.service import GameService

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
state = args.output/'state'
original = Path('/home/lino/.local/share/gamedock')
for relative in ('gamedock.db', 'catalog/catalog.sqlite3'):
    source, target = original/relative, state/relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        with sqlite3.connect(source.as_uri()+'?mode=ro', uri=True) as src, sqlite3.connect(target) as dst:
            src.backup(dst)
catalog = CatalogService(state)
with catalog.store.connect() as connection:
    row = connection.execute('SELECT id FROM entries WHERE url=?',
                             ('https://repack-games.com/satisfactory-rune-free-download/',)).fetchone()
assert row is not None
entry = catalog.artwork(row['id'], screenshots=True)
assert Path(entry['cover_path']).is_file()
service = GameService(state)
games = service.list_games()
for game in games:
    if game.get('app_id') == '526870':
        service.update_game(game['id'], {'cover_path': entry['cover_path']})
proof = {'scope': 'Actual source artwork and snapshot of local library metadata; no game transfer or execution',
         'state': str(state), 'indexed': catalog.stats()['indexed'], 'local_records': len(games),
         'source': entry['url'], 'cover_path': entry['cover_path'],
         'screenshot_paths': entry['screenshot_paths'], 'description': entry['description']}
(args.output/'source-preview-proof.json').write_text(json.dumps(proof, indent=2))
print(json.dumps(proof, indent=2))
