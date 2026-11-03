"""Read actual public page artwork selectors without downloading game payloads."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from bs4 import BeautifulSoup

from gamedock.catalog import CatalogService

scratch = Path.home()/'.hermes/cache/scratch/gamedock-source-probe'
service = CatalogService(scratch)
path = Path.home()/'.local/share/gamedock/catalog/catalog.sqlite3'
with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as conn:
    row = conn.execute("SELECT id,url FROM entries WHERE title LIKE '%Satisfactory%' LIMIT 1").fetchone()
urls = [row[1] if row else 'https://repack-games.com/027-tenoke-free-download/']
results = []
for url in urls:
    body, final = service._fetch_checked(url, 3*1024*1024)
    soup = BeautifulSoup(body, 'html.parser')
    article = soup.find('article')
    assert article is not None
    results.append({'url': final, 'og_images': [dict(x.attrs) for x in soup.select('meta[property="og:image"]')],
                    'images': [dict(x.attrs) for x in article.select('img')[:8]],
                    'paragraphs': [x.get_text(' ', strip=True)[:180] for x in article.select('p')[:3]]})
print(json.dumps(results, ensure_ascii=False, indent=2))
(scratch/'selectors.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
