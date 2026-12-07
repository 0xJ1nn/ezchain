# SPDX-License-Identifier: AGPL-3.0-or-later
"""Local Solana signing endpoint for the wallet-standard test stub.

The keypair is generated for one validator run and stays in the bench state directory.
The browser stub sends transaction bytes here and receives a signature; neither the key
nor a signed transaction is written to the repository or read from app config.
"""

from __future__ import annotations

import argparse
import base64
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(raw: bytes) -> str:
    """Encode bytes in base58 without a dependency."""
    number = int.from_bytes(raw, "big")
    encoded = ""
    while number:
        number, index = divmod(number, 58)
        encoded = ALPHABET[index] + encoded
    padding = len(raw) - len(raw.lstrip(b"\x00"))
    return "1" * padding + encoded


def b58decode(text: str) -> bytes:
    """Decode a base58 string without a dependency."""
    number = 0
    for char in text:
        number = number * 58 + ALPHABET.index(char)
    raw = number.to_bytes((number.bit_length() + 7) // 8, "big")
    padding = len(text) - len(text.lstrip("1"))
    return b"\x00" * padding + raw


def load_key(path: str) -> Ed25519PrivateKey:
    """Read the per-run validator identity and return its signing key."""
    with open(path, encoding="utf-8") as handle:
        values = json.load(handle)
    if isinstance(values, list):
        raw = bytes(values)
    else:
        raw = base64.b64decode(values)
    return Ed25519PrivateKey.from_private_bytes(raw[:32])


def make_handler(key: Ed25519PrivateKey) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/sign":
                self.send_error(404)
                return
            if self.client_address[0] not in {"127.0.0.1", "::1"}:
                self.send_error(403)
                return
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length))
            raw = b58decode(payload["transaction"])
            signature = key.sign(raw)
            body = json.dumps(
                {
                    "signature": b58encode(signature),
                    "public_key": b58encode(key.public_key().public_bytes_raw()),
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "content-type")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            # A log line here could carry a transaction; neither is needed evidence.
            return

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    key = load_key(args.key)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(key))
    server.serve_forever()


if __name__ == "__main__":
    main()
