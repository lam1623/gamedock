"""Software page and game software section labels (#13), Spanish (default) and English.

Dynamic values (runner names, versions, paths, game names) are never translated; they are inserted
into these templates with ``str.format`` keywords.
"""

from __future__ import annotations

import re

STRINGS: dict[str, dict[str, str]] = {
    "es": {
        "sw.loading": "Leyendo el software instalado",
        "sw.runners.one": "1 runner",
        "sw.runners.many": "{count} runners",
        "sw.ready.one": "1 listo",
        "sw.ready.many": "{count} listos",
        "sw.runners": "Runners",
        "sw.layers": "Capas de traducción",
        "sw.refresh": "Volver a leer",
        "sw.more": "Más versiones",
        "more.hint": "GE-Proton desde GitHub. Cada descarga se comprueba antes de instalarla en {path}.",
        "more.hint.nowhere": "GE-Proton desde GitHub. Hace falta Steam para instalarlo.",
        "more.loading": "Buscando versiones",
        "more.error": "No se pudieron leer las versiones: {message}",
        "more.none": "No hay versiones que se puedan comprobar.",
        "more.install": "Instalar",
        "more.installed": "Instalada",
        "more.cancel": "Cancelar",
        "more.prerelease": "prueba",
        "more.phase.download": "Descargando {done} de {total}",
        "more.phase.verify": "Comprobando",
        "more.phase.extract": "Extrayendo",
        "more.phase.done": "Instalada",
        "more.done": "{name} instalado. Ya se puede elegir en cada juego.",
        "more.failed": "No se instaló {tag}: {message}",
        "more.cancelled": "Instalación de {tag} cancelada.",
        "sw.info": "Detalles",
        "sw.empty": "No hay runners. Instala Proton desde Steam.",
        "sw.error": "No se pudo leer el software: {message}",
        "sw.unsupported": "Esta versión de GameDock no puede leer el software.",
        "sw.unmatched": "{name} usa un runner que no está: {runtime}",
        "col.runner": "Runner",
        "col.version": "Versión",
        "col.wine": "Wine",
        "col.dxvk": "DXVK",
        "col.vkd3d": "VKD3D-Proton",
        "col.games": "Juegos",
        "col.state": "Estado",
        "state.ready": "Listo",
        "state.incomplete": "No instalado",
        "state.runtime_missing": "Falta el runtime",
        "where.flatpak": "Steam Flatpak",
        "where.native": "Steam",
        "where.compat": "compatibilitytools.d",
        "where.default": "Por defecto",
        "games.none": "Ninguno",
        "games.auto": "{name} (por defecto)",
        "detail.path": "Carpeta: {path}",
        "detail.runtime": "Runtime de Steam: {runtime}",
        "detail.nvapi": "DXVK-NVAPI: {version}",
        "detail.read": "Versiones leídas de sus archivos, sin ejecutar nada.",
        "detail.incomplete": "Steam lo quitó y dejó la carpeta. Instálalo de nuevo desde Steam para poder elegirlo.",
        "detail.runtime_missing": "Necesita {runtime}, que no está instalado. Instálalo desde Steam.",
        "layer.dxvk": "DirectX 9, 10 y 11 sobre Vulkan",
        "layer.vkd3d": "DirectX 12 sobre Vulkan",
        "layer.in": "{version} en {runner}",
        "layer.none": "Ningún runner la incluye",
        "layer.dxvk.info": "Traduce Direct3D 9, 10 y 11 a Vulkan. Cada runner trae su versión; "
                           "un juego usa la de su runner.",
        "layer.vkd3d.info": "Traduce Direct3D 12 a Vulkan. Cada runner trae su versión; "
                            "un juego usa la de su runner.",
        # game section
        "game.title": "Software",
        "game.loading": "Leyendo el software del juego",
        "game.runner": "Runner",
        "game.renderer": "Modo gráfico",
        "game.direct3d": "Direct3D",
        "game.prefix": "Prefix",
        "game.deps": "Instalado",
        "game.auto": "Por defecto",
        "game.auto.none": "Por defecto (ninguno disponible)",
        "game.runner.gone": "{name} (no disponible)",
        "game.layers": "Wine {wine} · DXVK {dxvk} · VKD3D-Proton {vkd3d}",
        "game.layers.auto": "{name} · Wine {wine} · DXVK {dxvk} · VKD3D-Proton {vkd3d}",
        "game.saved": "Se usará en el próximo Jugar y Preparar.",
        "game.save.error": "No se pudo guardar: {message}",
        "game.error": "No se pudo leer el software del juego: {message}",
        "game.linux": "Juego nativo de Linux: no usa Proton ni capas de traducción.",
        "game.renderer.fixed": "Lo elige el juego",
        "game.d3d.imports": "{apis}, según las importaciones del ejecutable",
        "game.d3d.unreal": "{apis}: Unreal los carga al iniciar (módulos RHI incluidos)",
        "game.d3d.runtime": "Unreal lo carga al iniciar; no se ve en el ejecutable",
        "game.d3d.none": "El ejecutable no importa Direct3D",
        "game.d3d.error": "No se pudo leer el ejecutable",
        "game.prefix.built": "Creado con {built} {version}",
        "game.prefix.version": "Creado con Proton {version}",
        "game.prefix.wine": "Prefix de Wine",
        "game.prefix.missing": "Aún no existe; Preparar lo crea.",
        "game.deps.none": "Nada instalado aparte de Wine",
        "game.deps.more": "y {count} más",
        "game.dlls": "DLL nativas: {families}",
        "game.dlls.none": "Las DLL de DirectX son las de Wine",
        "game.deps.info": "Leído del registro del prefix (system.reg) y de las DLL de system32, sin ejecutar nada.",
        "renderer.auto": "Automático",
        "renderer.dx11": "DirectX 11",
        "renderer.dx12": "DirectX 12",
        "renderer.vulkan": "Vulkan",
        "api.ddraw": "DirectDraw",
        "api.dx8": "DirectX 8",
        "api.dx9": "DirectX 9",
        "api.dx10": "DirectX 10",
        "api.dx11": "DirectX 11",
        "api.dx12": "DirectX 12",
        "api.vulkan": "Vulkan",
        "api.opengl": "OpenGL",
        "family.d3dx9": "D3DX9",
        "family.d3dx10": "D3DX10",
        "family.d3dx11": "D3DX11",
        "family.d3dcompiler": "D3DCompiler",
        "family.xinput": "XInput",
        "family.xaudio": "XAudio2",
        "family.xact": "XACT",
        "family.vcruntime": "VC++",
        "family.physx": "PhysX",
        "list.and": "{head} y {last}",
    },
    "en": {
        "sw.loading": "Reading installed software",
        "sw.runners.one": "1 runner",
        "sw.runners.many": "{count} runners",
        "sw.ready.one": "1 ready",
        "sw.ready.many": "{count} ready",
        "sw.runners": "Runners",
        "sw.layers": "Translation layers",
        "sw.refresh": "Read again",
        "sw.more": "More versions",
        "more.hint": "GE-Proton from GitHub. Each download is checked before it is installed in {path}.",
        "more.hint.nowhere": "GE-Proton from GitHub. Steam is needed to install it.",
        "more.loading": "Looking for versions",
        "more.error": "Could not read the versions: {message}",
        "more.none": "No versions that can be checked.",
        "more.install": "Install",
        "more.installed": "Installed",
        "more.cancel": "Cancel",
        "more.prerelease": "test",
        "more.phase.download": "Downloading {done} of {total}",
        "more.phase.verify": "Checking",
        "more.phase.extract": "Extracting",
        "more.phase.done": "Installed",
        "more.done": "{name} installed. It can be chosen in each game now.",
        "more.failed": "{tag} was not installed: {message}",
        "more.cancelled": "Installing {tag} was cancelled.",
        "sw.info": "Details",
        "sw.empty": "No runners. Install Proton from Steam.",
        "sw.error": "Could not read the software: {message}",
        "sw.unsupported": "This GameDock version cannot read the software.",
        "sw.unmatched": "{name} uses a runner that is gone: {runtime}",
        "col.runner": "Runner",
        "col.version": "Version",
        "col.wine": "Wine",
        "col.dxvk": "DXVK",
        "col.vkd3d": "VKD3D-Proton",
        "col.games": "Games",
        "col.state": "State",
        "state.ready": "Ready",
        "state.incomplete": "Not installed",
        "state.runtime_missing": "Runtime missing",
        "where.flatpak": "Steam Flatpak",
        "where.native": "Steam",
        "where.compat": "compatibilitytools.d",
        "where.default": "Default",
        "games.none": "None",
        "games.auto": "{name} (default)",
        "detail.path": "Folder: {path}",
        "detail.runtime": "Steam runtime: {runtime}",
        "detail.nvapi": "DXVK-NVAPI: {version}",
        "detail.read": "Versions read from its files, nothing executed.",
        "detail.incomplete": "Steam removed it and left the folder. Install it again from Steam to choose it.",
        "detail.runtime_missing": "It needs {runtime}, which is not installed. Install it from Steam.",
        "layer.dxvk": "DirectX 9, 10 and 11 on Vulkan",
        "layer.vkd3d": "DirectX 12 on Vulkan",
        "layer.in": "{version} in {runner}",
        "layer.none": "No runner includes it",
        "layer.dxvk.info": "Translates Direct3D 9, 10 and 11 to Vulkan. Each runner brings its own version; "
                           "a game uses its runner's.",
        "layer.vkd3d.info": "Translates Direct3D 12 to Vulkan. Each runner brings its own version; "
                            "a game uses its runner's.",
        "game.title": "Software",
        "game.loading": "Reading the game's software",
        "game.runner": "Runner",
        "game.renderer": "Graphics mode",
        "game.direct3d": "Direct3D",
        "game.prefix": "Prefix",
        "game.deps": "Installed",
        "game.auto": "Default",
        "game.auto.none": "Default (none available)",
        "game.runner.gone": "{name} (not available)",
        "game.layers": "Wine {wine} · DXVK {dxvk} · VKD3D-Proton {vkd3d}",
        "game.layers.auto": "{name} · Wine {wine} · DXVK {dxvk} · VKD3D-Proton {vkd3d}",
        "game.saved": "Used by the next Play and Prepare.",
        "game.save.error": "Could not save: {message}",
        "game.error": "Could not read the game's software: {message}",
        "game.linux": "Native Linux game: no Proton or translation layers.",
        "game.renderer.fixed": "Chosen by the game",
        "game.d3d.imports": "{apis}, from the executable's imports",
        "game.d3d.unreal": "{apis}: Unreal loads them at start (RHI modules shipped)",
        "game.d3d.runtime": "Unreal loads it at start; the executable does not show it",
        "game.d3d.none": "The executable imports no Direct3D",
        "game.d3d.error": "Could not read the executable",
        "game.prefix.built": "Created with {built} {version}",
        "game.prefix.version": "Created with Proton {version}",
        "game.prefix.wine": "Wine prefix",
        "game.prefix.missing": "Not created yet; Prepare creates it.",
        "game.deps.none": "Nothing installed besides Wine",
        "game.deps.more": "and {count} more",
        "game.dlls": "Native DLLs: {families}",
        "game.dlls.none": "DirectX DLLs are Wine's",
        "game.deps.info": "Read from the prefix registry (system.reg) and system32 DLLs, nothing executed.",
        "renderer.auto": "Automatic",
        "renderer.dx11": "DirectX 11",
        "renderer.dx12": "DirectX 12",
        "renderer.vulkan": "Vulkan",
        "api.ddraw": "DirectDraw",
        "api.dx8": "DirectX 8",
        "api.dx9": "DirectX 9",
        "api.dx10": "DirectX 10",
        "api.dx11": "DirectX 11",
        "api.dx12": "DirectX 12",
        "api.vulkan": "Vulkan",
        "api.opengl": "OpenGL",
        "family.d3dx9": "D3DX9",
        "family.d3dx10": "D3DX10",
        "family.d3dx11": "D3DX11",
        "family.d3dcompiler": "D3DCompiler",
        "family.xinput": "XInput",
        "family.xaudio": "XAudio2",
        "family.xact": "XACT",
        "family.vcruntime": "VC++",
        "family.physx": "PhysX",
        "list.and": "{head} and {last}",
    },
}

_GIT_SUFFIX = re.compile(r"-g[0-9a-f]{6,}$")


class SoftwareText:
    """Looks up a software label for one language, falling back to Spanish."""

    def __init__(self, language: str = "es") -> None:
        self.language = language if language in STRINGS else "es"
        self._table = STRINGS[self.language]

    def __call__(self, key: str, **values: object) -> str:
        text = self._table.get(key) or STRINGS["es"][key]
        return text.format(**values) if values else text

    def count(self, key: str, count: int) -> str:
        """``key.one`` for 1, else ``key.many`` with ``count``."""
        return self(f"{key}.one") if count == 1 else self(f"{key}.many", count=count)

    def size(self, value: int | None) -> str:
        """Decimal sizes as downloads show them: 567 MB, 1,2 GB."""
        if not value:
            return "?"
        amount = float(value)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if amount < 1000 or unit == "TB":
                text = f"{int(round(amount))}" if unit in ("B", "KB", "MB") or amount >= 100 else f"{amount:.1f}"
                return f"{text.replace('.', ',') if self.language == 'es' else text} {unit}"
            amount /= 1000
        return f"{value} B"  # pragma: no cover

    def join(self, items: list[str]) -> str:
        if len(items) <= 1:
            return "".join(items)
        return self("list.and", head=", ".join(items[:-1]), last=items[-1])


def short_version(value: str) -> str:
    """Layer versions as people read them: ``v3.1.1-97-ga78a467ca`` -> ``3.1.1-97``."""
    text = _GIT_SUFFIX.sub("", value.strip())
    for prefix in ("vkd3d-proton-", "vkd3d-", "dxvk-", "v"):
        if text.startswith(prefix) and len(text) > len(prefix) and text[len(prefix)].isdigit():
            return text[len(prefix):]
    return text
