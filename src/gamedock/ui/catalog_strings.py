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
        "catalog.games.one": "{count} juego",
        "catalog.games.many": "{count} juegos",
        "catalog.age.now": "Actualizado ahora",
        "catalog.age.min": "Actualizado hace {count} min",
        "catalog.age.hours": "Actualizado hace {count} h",
        "catalog.age.days": "Actualizado hace {count} d",
        "catalog.age.none": "Sin índice todavía",
        "catalog.refresh": "Actualizar catálogo",
        "catalog.refreshing": "Actualizando el catálogo",
        "catalog.refresh.failed": "No se pudo actualizar: {message}",
        "catalog.sort.name": "Ordenar",
        "sort.recent": "Más recientes",
        "sort.az": "A-Z",
        "catalog.grid.name": "Juegos del catálogo",
        "catalog.games.search": "Buscar un juego",
        "catalog.games.search.name": "Buscar en el catálogo",
        "catalog.games.empty": "Ningún juego coincide con la búsqueda.",
        "catalog.games.empty_index": "El catálogo está vacío. Pulsa Actualizar catálogo.",
        "catalog.back": "Volver",
        "game.versions.one": "{count} versión",
        "game.versions.many": "{count} versiones",
        "game.read_more": "Leer más",
        "game.read_less": "Leer menos",
        "game.versions": "Versiones",
        "game.recommended": "Recomendada",
        "game.recommend.checking": "Buscando una versión que se instale sola",
        "game.recommend.none": "Ninguna de las {count} versiones revisadas se instala sola",
        "game.recommend.none.one": "La única versión no se instala sola",
        "game.source": "Fuente",
        "game.source.auto": "{host}, automática",
        "game.source.manual": "{host}, abre el navegador",
        "game.source.none": "Esta versión no publica enlaces",
        "game.source.manual_only": "Esta versión solo tiene enlaces manuales",
        "game.versions.all": "Ver las {count} versiones",
        "game.versions.less": "Ver menos",
        "game.source.loading": "Buscando enlaces",
        "game.source.menu": "Elegir enlace",
        "game.install": "Instalar",
        "game.download_only": "Solo descargar",
        "game.play": "Jugar",
        "game.update_to": "Actualizar a {label}",
        "game.open_link": "Abrir en el navegador",
        "game.shots": "Capturas",
        "game.shot.name": "Captura {number} de {title}",
        "game.shot.prev": "Anterior",
        "game.shot.next": "Siguiente",
        "game.installed": "Instalado",
        "game.load.error": "No se pudo leer la página: {message}",
        "game.install.unavailable": "La instalación aún no está disponible.",
        "tip.install": "Descarga, extrae, instala y prepara el juego. Nada se ejecuta sin tu clic.",
        "tip.download_only": "Descarga el archivo y espera en Descargas.",
        "month.1": "ene",
        "month.2": "feb",
        "month.3": "mar",
        "month.4": "abr",
        "month.5": "may",
        "month.6": "jun",
        "month.7": "jul",
        "month.8": "ago",
        "month.9": "sept",
        "month.10": "oct",
        "month.11": "nov",
        "month.12": "dic",
        "dl.active": "En curso",
        "dl.history": "Historial",
        "dl.empty": "Sin descargas",
        "dl.empty.hint": "Lo que instales desde el catálogo aparece aquí.",
        "dl.browse": "Explorar catálogo",
        "dl.count": "{count} en curso",
        "dl.list.name": "Instalaciones",
        "dl.cancel": "Cancelar",
        "dl.continue": "Continuar: {stage}",
        "dl.choose": "Elegir ejecutable",
        "dl.installer": "Completa el instalador",
        "dl.retry": "Reintentar",
        "dl.repair": "Reparar",
        "dl.play": "Jugar",
        "dl.dismiss": "Quitar del historial",
        "dl.repaired": "Sandbox reparado. Pulsa Reintentar.",
        "dl.repair_failed": "No se pudo reparar: {message}",
        "dl.unavailable": "Las instalaciones aún no están disponibles.",
        "dl.error": "Error: {message}",
        "dl.choice": "Elige el ejecutable del juego",
        "dl.waiting": "En pausa",
        "dl.local": "Archivo local",
        "dl.eta.s": "{count} s",
        "dl.eta.m": "{count} min",
        "dl.eta.h": "{hours} h {minutes} min",
        "dl.bytes": "{done} de {total}",
        "stage.queued": "En cola",
        "stage.resolving": "Buscando el enlace",
        "stage.downloading": "Descargando",
        "stage.extracting": "Extrayendo",
        "stage.installing": "Instalando",
        "stage.detecting": "Buscando el ejecutable",
        "stage.registering": "Añadiendo a la biblioteca",
        "stage.preparing": "Preparando",
        "stage.shortcut": "Creando acceso directo",
        "stage.ready": "Listo",
        "stage.waiting": "En pausa",
        "stage.failed": "Error",
        "stage.cancelled": "Cancelado",
        "next.resolving": "Buscar enlace",
        "next.downloading": "Descargar",
        "next.extracting": "Extraer",
        "next.installing": "Instalar",
        "next.detecting": "Detectar",
        "next.registering": "Añadir",
        "next.preparing": "Preparar",
        "next.shortcut": "Crear acceso",
        "choice.title": "Elige el ejecutable",
        "choice.text": "Hay varios ejecutables. Elige el del juego.",
        "choice.ok": "Usar este",
        "choice.cancel": "Cancelar",
        "ready.resolving": "Listo para buscar el enlace",
        "ready.downloading": "Listo para descargar",
        "ready.extracting": "Listo para extraer",
        "ready.installing": "Listo para instalar",
        "ready.detecting": "Listo para buscar el ejecutable",
        "ready.registering": "Listo para añadir a la biblioteca",
        "ready.preparing": "Listo para preparar",
        "ready.shortcut": "Listo para crear el acceso directo",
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
        "catalog.games.one": "{count} game",
        "catalog.games.many": "{count} games",
        "catalog.age.now": "Updated just now",
        "catalog.age.min": "Updated {count} min ago",
        "catalog.age.hours": "Updated {count} h ago",
        "catalog.age.days": "Updated {count} d ago",
        "catalog.age.none": "No index yet",
        "catalog.refresh": "Refresh catalog",
        "catalog.refreshing": "Refreshing the catalog",
        "catalog.refresh.failed": "Could not refresh: {message}",
        "catalog.sort.name": "Sort",
        "sort.recent": "Most recent",
        "sort.az": "A-Z",
        "catalog.grid.name": "Catalog games",
        "catalog.games.search": "Search for a game",
        "catalog.games.search.name": "Search the catalog",
        "catalog.games.empty": "No game matches the search.",
        "catalog.games.empty_index": "The catalog is empty. Press Refresh catalog.",
        "catalog.back": "Back",
        "game.versions.one": "{count} version",
        "game.versions.many": "{count} versions",
        "game.read_more": "Read more",
        "game.read_less": "Read less",
        "game.versions": "Versions",
        "game.recommended": "Recommended",
        "game.recommend.checking": "Looking for a version that installs by itself",
        "game.recommend.none": "None of the {count} versions checked installs by itself",
        "game.recommend.none.one": "The only version does not install by itself",
        "game.source": "Source",
        "game.source.auto": "{host}, automatic",
        "game.source.manual": "{host}, opens the browser",
        "game.source.none": "This version publishes no links",
        "game.source.manual_only": "This version only has manual links",
        "game.versions.all": "Show all {count} versions",
        "game.versions.less": "Show fewer",
        "game.source.loading": "Looking for links",
        "game.source.menu": "Choose link",
        "game.install": "Install",
        "game.download_only": "Download only",
        "game.play": "Play",
        "game.update_to": "Update to {label}",
        "game.open_link": "Open in browser",
        "game.shots": "Screenshots",
        "game.shot.name": "Screenshot {number} of {title}",
        "game.shot.prev": "Previous",
        "game.shot.next": "Next",
        "game.installed": "Installed",
        "game.load.error": "Could not read the page: {message}",
        "game.install.unavailable": "Installation is not available yet.",
        "tip.install": "Downloads, extracts, installs and prepares the game. Nothing runs without your click.",
        "tip.download_only": "Downloads the archive and waits in Downloads.",
        "month.1": "Jan",
        "month.2": "Feb",
        "month.3": "Mar",
        "month.4": "Apr",
        "month.5": "May",
        "month.6": "Jun",
        "month.7": "Jul",
        "month.8": "Aug",
        "month.9": "Sep",
        "month.10": "Oct",
        "month.11": "Nov",
        "month.12": "Dec",
        "dl.active": "In progress",
        "dl.history": "History",
        "dl.empty": "No downloads",
        "dl.empty.hint": "What you install from the catalog shows up here.",
        "dl.browse": "Browse catalog",
        "dl.count": "{count} in progress",
        "dl.list.name": "Installs",
        "dl.cancel": "Cancel",
        "dl.continue": "Continue: {stage}",
        "dl.choose": "Choose executable",
        "dl.installer": "Finish the installer",
        "dl.retry": "Retry",
        "dl.repair": "Repair",
        "dl.play": "Play",
        "dl.dismiss": "Remove from history",
        "dl.repaired": "Sandbox repaired. Press Retry.",
        "dl.repair_failed": "Could not repair: {message}",
        "dl.unavailable": "Installs are not available yet.",
        "dl.error": "Error: {message}",
        "dl.choice": "Choose the game executable",
        "dl.waiting": "Paused",
        "dl.local": "Local file",
        "dl.eta.s": "{count} s",
        "dl.eta.m": "{count} min",
        "dl.eta.h": "{hours} h {minutes} min",
        "dl.bytes": "{done} of {total}",
        "stage.queued": "Queued",
        "stage.resolving": "Resolving the link",
        "stage.downloading": "Downloading",
        "stage.extracting": "Extracting",
        "stage.installing": "Installing",
        "stage.detecting": "Finding the executable",
        "stage.registering": "Adding to the library",
        "stage.preparing": "Preparing",
        "stage.shortcut": "Creating shortcut",
        "stage.ready": "Ready",
        "stage.waiting": "Paused",
        "stage.failed": "Error",
        "stage.cancelled": "Cancelled",
        "next.resolving": "Resolve link",
        "next.downloading": "Download",
        "next.extracting": "Extract",
        "next.installing": "Install",
        "next.detecting": "Detect",
        "next.registering": "Add",
        "next.preparing": "Prepare",
        "next.shortcut": "Create shortcut",
        "choice.title": "Choose the executable",
        "choice.text": "There are several executables. Pick the game's.",
        "choice.ok": "Use this one",
        "choice.cancel": "Cancel",
        "ready.resolving": "Ready to resolve the link",
        "ready.downloading": "Ready to download",
        "ready.extracting": "Ready to extract",
        "ready.installing": "Ready to install",
        "ready.detecting": "Ready to find the executable",
        "ready.registering": "Ready to add to the library",
        "ready.preparing": "Ready to prepare",
        "ready.shortcut": "Ready to create the shortcut",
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

    def decimal(self, value: float, digits: int = 1) -> str:
        text = f"{value:.{digits}f}"
        return text.replace(".", ",") if self.language == "es" else text

    def bytes(self, value: int | None) -> str:
        """Decimal byte size for transfers: 1,2 GB, 830 MB, 12 KB."""
        if value is None:
            return "?"
        amount = float(value)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if amount < 1000 or unit == "TB":
                if unit in ("B", "KB") or amount >= 100:
                    return f"{int(round(amount))} {unit}"
                return f"{self.decimal(amount)} {unit}"
            amount /= 1000
        return f"{value} B"  # pragma: no cover

    def speed(self, value: float) -> str:
        amount = float(value)
        for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
            if amount < 1000 or unit == "GB/s":
                return (f"{int(round(amount))} {unit}" if amount >= 10 or unit == "B/s"
                        else f"{self.decimal(amount)} {unit}")
            amount /= 1000
        return ""  # pragma: no cover

    def eta(self, seconds: int | None) -> str:
        if seconds is None or seconds < 0:
            return ""
        if seconds < 60:
            return self("dl.eta.s", count=int(seconds))
        if seconds < 3600:
            return self("dl.eta.m", count=max(1, round(seconds / 60)))
        return self("dl.eta.h", hours=int(seconds // 3600), minutes=int(seconds % 3600 // 60))

    def short_date(self, iso: str) -> str:
        """'2026-10-30' as '30 oct' (es) or 'Oct 30' (en); '' when not a date."""
        try:
            year, month, day = (int(part) for part in iso[:10].split("-"))
        except (ValueError, AttributeError):
            return ""
        if not 1 <= month <= 12:
            return ""
        name = self(f"month.{month}")
        return f"{name} {day}" if self.language == "en" else f"{day} {name}"

    def age(self, seconds: float | None) -> str:
        if seconds is None:
            return self("catalog.age.none")
        if seconds < 90:
            return self("catalog.age.now")
        if seconds < 3600:
            return self("catalog.age.min", count=round(seconds / 60))
        if seconds < 86400 * 2:
            return self("catalog.age.hours", count=round(seconds / 3600))
        return self("catalog.age.days", count=round(seconds / 86400))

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
