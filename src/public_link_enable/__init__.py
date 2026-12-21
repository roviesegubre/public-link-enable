"""public-link-enable package."""

__version__ = "0.1.0"


def healthcheck() -> dict[str, str]:
    """Return basic package status."""
    return {"status": "ok", "version": __version__}
