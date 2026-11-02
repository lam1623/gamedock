"""Error type shared by every backend module."""


class GameDockError(Exception):
    """Human-readable error. The message is shown as-is by the UI and the CLI."""
