"""The capture page's version (Section 3.21; owner, 11 Nov: after an update a phone's page stops and says why).

One fingerprint of the capture page's three CODE files (captura.html, captura.js, app.js). The page loads a fourth
file, app.css, left out on purpose: the seven pages share it, and a style-only change must not stop every camera
phone. The api puts the fingerprint in /api/captura/yo and in every push reply; a page that loaded an older one
stops, says "Se actualizó el sistema" and comes back with one tap. The bot compares it with the last one the
bitácora holds and tells each restaurant's group once per change. An update that leaves these three files as they
were (a style-only change included) stops nobody, like a plain restart.

Read from the image's own files, so the api and the bot of one build always agree. Nothing here writes.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
CAPTURA_FILES = (
    FRONTEND_DIR / "pages" / "captura.html",
    FRONTEND_DIR / "static" / "captura.js",
    FRONTEND_DIR / "static" / "app.js",
)
VERSION_LEN = 12                    # hex characters of the fingerprint: plenty to tell two builds apart

_cache: tuple[tuple[tuple[int, int], ...], str] | None = None


def captura_version() -> str:
    """The fingerprint of the capture page's files, or "" when one is missing (the page then never stops by itself).
    Computed again only when a file's size or time changed."""
    global _cache
    try:
        stamp = tuple((path.stat().st_mtime_ns, path.stat().st_size) for path in CAPTURA_FILES)
    except OSError:
        return ""
    if _cache is not None and _cache[0] == stamp:
        return _cache[1]
    digest = hashlib.sha256()
    try:
        for path in CAPTURA_FILES:
            digest.update(path.read_bytes())
            digest.update(b"\0")
    except OSError:
        return ""
    version = digest.hexdigest()[:VERSION_LEN]
    _cache = (stamp, version)
    return version
