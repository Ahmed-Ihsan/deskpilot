"""Ask a running DeskPilot the way the phone app does, and print what comes back and when.

    python scripts/phone_check.py link 'deskpilot://pair?…'      # the link that "Copy link" gives
    python scripts/phone_check.py ask "How much?" [--photo paper.jpg] [--audio question.wav] [--documents]
    python scripts/phone_check.py find | hello | stop

The link is kept in ~/.cache/deskpilot-phone-check.json, readable by you only.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import os
import socket
import ssl
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

KEPT = Path.home() / ".cache" / "deskpilot-phone-check.json"


def request(known: dict, method: str, path: str, body: dict | None = None) -> http.client.HTTPResponse:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # the fingerprint is checked instead
    link = http.client.HTTPSConnection(known["address"], known["port"], context=context, timeout=90)
    link.connect()
    if hashlib.sha256(link.sock.getpeercert(binary_form=True)).hexdigest() != known["fingerprint"]:
        sys.exit("this is another computer: its certificate is not the one in the link")
    headers = {"Authorization": f"Bearer {known['token']}"} if "token" in known else {}
    link.request(method, path, json.dumps(body) if body is not None else None, headers)
    return link.getresponse()


def pair(link: str) -> None:
    parts = {key: values[0] for key, values in parse_qs(urlsplit(link).query).items()}
    for address in parts["a"].split(","):
        known = {"address": address, "port": int(parts["p"]), "fingerprint": parts["f"]}
        try:
            reply = request(known, "POST", "/v1/pair", {"code": parts["c"], "name": "phone_check"})
        except OSError as exc:
            print(f"{address}: {exc}")
            continue
        data = json.loads(reply.read())
        if reply.status != 200:
            sys.exit(f"{reply.status} {data}")
        with os.fdopen(os.open(KEPT, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
            json.dump({**known, "token": data["token"]}, handle)
        print(f"linked to {data['computer']}")
        return
    sys.exit("no address could be reached")


def find(known: dict) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(2)
        sock.sendto(f"deskpilot?1 {known['fingerprint'][:16]}".encode(), ("255.255.255.255", known["port"]))
        print(*sock.recvfrom(200))


def ask(known: dict, args: argparse.Namespace) -> None:
    body: dict = {"text": args.text, "documents": args.documents}
    for key in ("photo", "audio"):
        if path := getattr(args, key):
            body[key] = base64.b64encode(Path(path).read_bytes()).decode()
    started, first = time.monotonic(), 0.0
    reply = request(known, "POST", "/v1/ask", body)
    if reply.status != 200:
        sys.exit(f"{reply.status} {reply.read().decode()}")
    for raw in reply:
        line = json.loads(raw)
        if line["type"] == "chunk":
            first = first or time.monotonic() - started
            continue
        print(f"{time.monotonic() - started:6.2f}s  {json.dumps(line, ensure_ascii=False)}")
    print(f"first words after {first:.2f}s")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("link").add_argument("link")
    asking = commands.add_parser("ask")
    asking.add_argument("text", nargs="?", default="")
    asking.add_argument("--photo")
    asking.add_argument("--audio")
    asking.add_argument("--documents", action="store_true")
    for name in ("find", "hello", "stop"):
        commands.add_parser(name)
    args = parser.parse_args()
    if args.command == "link":
        pair(args.link)
        return
    known = json.loads(KEPT.read_text())
    if args.command == "find":
        find(known)
    elif args.command == "ask":
        ask(known, args)
    else:
        method = "GET" if args.command == "hello" else "POST"
        print(request(known, method, f"/v1/{args.command}").read().decode())


if __name__ == "__main__":
    main()
