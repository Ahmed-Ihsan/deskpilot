"""Where this computer can be reached on the local network."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from ipaddress import AddressValueError, IPv4Address, IPv4Network

from deskpilot.platform.conda import load_kerberos

_LOCAL = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8")))
#: Networks inside this computer, or not the one the phone is on.
_NOT_THE_LAN = ("lo", "docker", "br-", "veth", "virbr", "vmnet", "vbox", "tailscale", "tun", "wg", "podman", "cni")


def is_local(address: str) -> bool:
    try:
        parsed = IPv4Address(address)
    except AddressValueError:
        return False
    return any(parsed in network for network in _LOCAL)


def pick(interfaces: Iterable[tuple[str, str]]) -> list[str]:
    """The addresses to offer, from (interface name, IPv4 address)."""
    return [address for name, address in interfaces
            if not name.lower().startswith(_NOT_THE_LAN) and is_local(address) and not address.startswith("127.")]


def own_addresses() -> list[str]:
    load_kerberos()
    from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface

    flags = QNetworkInterface.InterfaceFlag
    return pick(
        (interface.name(), entry.ip().toString())
        for interface in QNetworkInterface.allInterfaces()
        if interface.flags() & flags.IsRunning and not interface.flags() & flags.IsLoopBack
        for entry in interface.addressEntries()
        if entry.ip().protocol() == QAbstractSocket.NetworkLayerProtocol.IPv4Protocol)


def pair_link(addresses: Sequence[str], port: int, fingerprint: str, code: str) -> str:
    """What the QR code says. Every part is made of letters and digits that need no escaping."""
    return f"deskpilot://pair?v=1&a={','.join(addresses)}&p={port}&f={fingerprint}&c={code}"
