"""The certificate that proves to a phone that it talks to this computer.

It is self-signed: the phone learns its fingerprint from the QR code and accepts no other one.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from deskpilot.phone.private import private_folder, write_private

log = logging.getLogger(__name__)

_LASTS = timedelta(days=20 * 365)


@dataclass(frozen=True)
class Identity:
    cert: Path
    key: Path
    #: SHA-256 of the certificate (DER) in hex
    fingerprint: str


def load_or_create(folder: Path) -> Identity:
    """The identity kept in ``folder``. A missing or damaged one is made again; phones then have to be linked again."""
    private_folder(folder)
    cert, key = folder / "cert.pem", folder / "key.pem"
    try:
        return Identity(cert, key, _fingerprint(cert, key))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError) as exc:
        log.warning("making a new identity for phones, the old one cannot be read: %s", exc)
    _create(cert, key)
    return Identity(cert, key, _fingerprint(cert, key))


def _fingerprint(cert: Path, key: Path) -> str:
    certificate = x509.load_pem_x509_certificate(cert.read_bytes())
    private = serialization.load_pem_private_key(key.read_bytes(), password=None)
    if private.public_key() != certificate.public_key():
        raise ValueError("the key does not belong to the certificate")
    return certificate.fingerprint(hashes.SHA256()).hex()


def _create(cert: Path, key: Path) -> None:
    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DeskPilot")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1)).not_valid_after(now + _LASTS)
        .sign(private, hashes.SHA256()))
    write_private(key, private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    write_private(cert, certificate.public_bytes(serialization.Encoding.PEM))
