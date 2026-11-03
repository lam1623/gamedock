"""Static catalog and download labels in Spanish (default) and English.

Dynamic values (titles, hosts, URLs, paths, service messages) are never translated; they are
inserted into these templates with ``str.format`` keywords.
"""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "es": {
        "nav.library": "Biblioteca",
        "nav.catalog": "Catálogo",
        "nav.downloads": "Descargas",
        "nav.browse": "Explorar catálogo",
        "downloads.active": "{name}, {count} en curso",
        "downloads.view": "Ver descargas",
        "downloads.pick": "Elige una descarga",
        "downloads.count.one": "{count} elemento",
        "downloads.count.many": "{count} elementos",
        "downloads.bar.more": "{title} y {more} más",
        "catalog.cover.name": "Portada de {title}",
        "catalog.cover.none": "Sin imagen",
        "catalog.shot.name": "Captura {number} de {title}",
        "nav.name": "Vista",
        "catalog.unavailable": "Catálogo no disponible: {message}",
        "catalog.search": "Buscar en el catálogo",
        "catalog.search.name": "Buscar páginas del catálogo",
        "catalog.scan": "Escanear",
        "catalog.stop": "Detener",
        "catalog.stopping": "Deteniendo",
        "catalog.more": "Más",
        "catalog.list.name": "Páginas del catálogo",
        "catalog.empty.index": "Sin índice. Pulsa Escanear.",
        "catalog.empty.match": "Nada coincide con la búsqueda.",
        "catalog.unverified": "Solo índice",
        "catalog.verified": "Ficha consultada",
        "catalog.count": "{indexed} páginas",
        "catalog.matched": "{matched} de {indexed} páginas",
        "catalog.complete": "Índice completo",
        "catalog.partial": "Índice parcial",
        "catalog.none": "Sin escanear",
        "catalog.scanning": "Escaneando {done} de {total}",
        "catalog.scanning.start": "Escaneando",
        "catalog.scan.done": "Escaneo: {done} de {total} sitemaps",
        "catalog.scan.errors": "Sitemaps con error: {count}. {first}",
        "catalog.no_data_dir": "sin carpeta de datos",
        "catalog.loading": "Cargando",
        "catalog.pick": "Elige una página",
        "catalog.details.loading": "Leyendo la página",
        "catalog.details.error": "No se pudo leer la página: {message}",
        "catalog.no_links": "La página no publica enlaces",
        "catalog.mirror.name": "Enlace de descarga",
        "catalog.mirror.manual": "{label} ({host}, manual)",
        "catalog.mirror.auto": "{label} ({host})",
        "catalog.retry": "Reintentar",
        "catalog.download": "Descargar",
        "catalog.open_link": "Abrir enlace",
        "catalog.error": "Error: {message}",
        "downloads.title": "Descargas",
        "downloads.list.name": "Cola de descargas",
        "downloads.empty": "Sin descargas",
        "downloads.cancel": "Cancelar",
        "downloads.extract": "Extraer",
        "downloads.exe.name": "Ejecutable",
        "downloads.register": "Agregar a biblioteca",
        "downloads.installer": "Es un instalador, no el juego.",
        "downloads.added": "Agregado: {name}",
        "downloads.bytes": "{done} de {total}",
        "job.starting": "Iniciando",
        "job.cancelling": "Cancelando",
        "job.downloading": "Descargando",
        "job.downloaded": "Descargado",
        "job.extracting": "Extrayendo",
        "job.ready": "Listo para agregar",
        "job.registered": "En biblioteca",
        "job.failed": "Error",
        "job.cancelled": "Cancelado",
        "tip.scan": "Lee el índice público de sitemaps de la fuente. No descarga juegos.",
        "tip.download": "Descarga solo este enlace. Nada se ejecuta al terminar.",
        "tip.open_link": "Este host necesita navegador, captcha o cuenta. Se abre fuera de GameDock.",
        "tip.unverified": "Etiqueta tomada de la dirección. Se verifica al abrir la página.",
        "tip.extract": "Extrae el archivo en una carpeta privada. El original se conserva.",
        "tip.register": "Agrega el ejecutable elegido. Luego usa Preparar y Jugar.",
        "tip.installer": "Un instalador no confirma que el juego funcione. Ejecútalo tú si lo eliges.",
        "tip.cancel": "Detiene la operación de esta fila.",
        "op.closing": "Cancelando operaciones del catálogo",
    },
    "en": {
        "nav.library": "Library",
        "nav.catalog": "Catalog",
        "nav.downloads": "Downloads",
        "nav.browse": "Browse catalog",
        "downloads.active": "{name}, {count} in progress",
        "downloads.view": "View downloads",
        "downloads.pick": "Pick a download",
        "downloads.count.one": "{count} item",
        "downloads.count.many": "{count} items",
        "downloads.bar.more": "{title} and {more} more",
        "catalog.cover.name": "Cover of {title}",
        "catalog.cover.none": "No image",
        "catalog.shot.name": "Screenshot {number} of {title}",
        "nav.name": "View",
        "catalog.unavailable": "Catalog unavailable: {message}",
        "catalog.search": "Search the catalog",
        "catalog.search.name": "Search catalog pages",
        "catalog.scan": "Scan",
        "catalog.stop": "Stop",
        "catalog.stopping": "Stopping",
        "catalog.more": "More",
        "catalog.list.name": "Catalog pages",
        "catalog.empty.index": "No index yet. Press Scan.",
        "catalog.empty.match": "Nothing matches the search.",
        "catalog.unverified": "Index only",
        "catalog.verified": "Page loaded",
        "catalog.count": "{indexed} pages",
        "catalog.matched": "{matched} of {indexed} pages",
        "catalog.complete": "Index complete",
        "catalog.partial": "Partial index",
        "catalog.none": "Not scanned",
        "catalog.scanning": "Scanning {done} of {total}",
        "catalog.scanning.start": "Scanning",
        "catalog.scan.done": "Scan: {done} of {total} sitemaps",
        "catalog.scan.errors": "Sitemaps with errors: {count}. {first}",
        "catalog.no_data_dir": "no data folder",
        "catalog.loading": "Loading",
        "catalog.pick": "Pick a page",
        "catalog.details.loading": "Reading the page",
        "catalog.details.error": "Could not read the page: {message}",
        "catalog.no_links": "The page publishes no links",
        "catalog.mirror.name": "Download link",
        "catalog.mirror.manual": "{label} ({host}, manual)",
        "catalog.mirror.auto": "{label} ({host})",
        "catalog.retry": "Retry",
        "catalog.download": "Download",
        "catalog.open_link": "Open link",
        "catalog.error": "Error: {message}",
        "downloads.title": "Downloads",
        "downloads.list.name": "Download queue",
        "downloads.empty": "No downloads",
        "downloads.cancel": "Cancel",
        "downloads.extract": "Extract",
        "downloads.exe.name": "Executable",
        "downloads.register": "Add to library",
        "downloads.installer": "This is an installer, not the game.",
        "downloads.added": "Added: {name}",
        "downloads.bytes": "{done} of {total}",
        "job.starting": "Starting",
        "job.cancelling": "Cancelling",
        "job.downloading": "Downloading",
        "job.downloaded": "Downloaded",
        "job.extracting": "Extracting",
        "job.ready": "Ready to add",
        "job.registered": "In library",
        "job.failed": "Error",
        "job.cancelled": "Cancelled",
        "tip.scan": "Reads the source's public sitemap index. It downloads no games.",
        "tip.download": "Downloads this link only. Nothing runs when it finishes.",
        "tip.open_link": "This host needs a browser, captcha or account. It opens outside GameDock.",
        "tip.unverified": "Label taken from the address. Verified when the page is opened.",
        "tip.extract": "Extracts the archive into a private folder. The original is kept.",
        "tip.register": "Adds the chosen executable. Then use Prepare and Play.",
        "tip.installer": "An installer does not confirm the game works. Run it yourself if you pick it.",
        "tip.cancel": "Stops this row's operation.",
        "op.closing": "Cancelling catalog operations",
    },
}


class CatalogText:
    """Looks up a catalog label for one language, falling back to Spanish."""

    def __init__(self, language: str = "es") -> None:
        self.language = language if language in STRINGS else "es"
        self._table = STRINGS[self.language]

    def __call__(self, key: str, **values: object) -> str:
        text = self._table.get(key) or STRINGS["es"][key]
        return text.format(**values) if values else text

    def number(self, value: int) -> str:
        text = f"{int(value):,}"
        return text.replace(",", ".") if self.language == "es" else text

    def size(self, value: int | None) -> str:
        """Human byte size: 512 B, 2,0 KB, 1,4 GB (decimal comma in Spanish)."""
        if value is None:
            return "?"
        amount = float(value)
        for unit in ("B", "KB", "MB", "GB"):
            if amount < 1024 or unit == "GB":
                if unit == "B":
                    return f"{int(amount)} B"
                text = f"{amount:.1f}"
                return f"{text.replace('.', ',') if self.language == 'es' else text} {unit}"
            amount /= 1024
        return f"{value} B"  # pragma: no cover - loop always returns
