"""Qt with conda's Python on Linux."""

from __future__ import annotations

import ctypes
import logging
import sys
from pathlib import Path

log = logging.getLogger(__name__)


def load_kerberos() -> None:
    """Call before the first import of a part of Qt that uses its network library (sound, speech).

    That library takes Kerberos from the system but its parts from conda, and the import fails. Once conda's
    own is loaded, Qt uses that one."""
    base = Path(sys.base_prefix)
    library = base / "lib" / "libgssapi_krb5.so.2"
    if sys.platform != "linux" or not (base / "conda-meta").is_dir() or not library.exists():
        return
    try:
        ctypes.CDLL(str(library))
    except OSError as exc:
        log.debug("conda's Kerberos did not load: %s", exc)
