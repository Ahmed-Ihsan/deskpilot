"""Which files usually hold secrets. They are never read, whoever asks."""

from __future__ import annotations

import re

_ENDINGS = (".env", ".pem", ".key", ".kdbx", ".p12", ".pfx", ".jks", ".keystore", ".ppk")
_NAMES = frozenset({".npmrc", ".pypirc", ".netrc", "_netrc", ".git-credentials", ".htpasswd", ".pgpass", "credentials",
                    "credentials.json", "secrets.json", "secrets.yml", "secrets.yaml", "secrets.toml"})
#: Private SSH keys: the usual names, and any "id_something" without an ending.
_SSH_KEY = re.compile(r"id_(rsa|dsa|ecdsa|ed25519|xmss)|id_[^.]*$")


def holds_secrets(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(_ENDINGS) or lower.startswith(".env") or lower in _NAMES or bool(_SSH_KEY.match(name))
