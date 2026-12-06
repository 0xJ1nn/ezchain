# SPDX-License-Identifier: AGPL-3.0-or-later
"""The owner's device as the signer: one immutable approval out, one signature back.

Owner decision 5 (2026-11-30) makes the user's own wallet the default custodian. This
module is the transport for that: the executor builds the transaction, binds it to the
approval exactly as the local path does, and hands the device a request that carries only
public facts — chain, cluster, what is bought or sold, the size, the floor, the recipient,
the program, the idempotency key and the two digests. The device answers with a signature
and the fingerprint it signed for. No key, seed, passphrase or handle secret crosses this
seam in either direction, because the request has nowhere to store one.

The device is not trusted to police the approval. Two checks sit here, behind the
pipeline's own:

* The bytes are decoded and compared with the approved intent *before* a request is made,
  so a changed chain, mint, amount, recipient or idempotency key refuses with a
  ``TRANSACTION_*`` code and the device is never asked.
* The answer must name the handle's fingerprint and echo both digests. A device that
  signs different bytes, answers for another key or stays silent produces no order.

An unreachable or declining device is a typed refusal from the vault reason family, so a
caller records one stable code and books nothing. The local vault keeps its own path and
is not consulted or altered by this one.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit

from ezchain_core import (
    CUSTODY_OWNER_MISMATCH,
    MAX_SIGNATURE_BYTES,
    TRANSACTION_APPROVAL_MISMATCH,
    TRANSACTION_DIGEST_MISMATCH,
    VAULT_APPROVAL_DENIED,
    VAULT_SIGN_FAILED,
    VAULT_UNREACHABLE,
    VAULT_WATCH_ONLY,
    ApprovedIntent,
    KeyHandle,
    PreparedTransaction,
    SignedTransaction,
    verify_prepared_transaction,
)

from .signing import SigningRefused

#: The largest answer the channel reads. A device relay returns one signature and three
#: digests; a body past this cap is not that answer, and reading it unbounded would let a
#: relay hold a worker while it streams.
MAX_DEVICE_BODY_BYTES = 1_048_576


class DeviceChannelError(RuntimeError):
    """The device could not be asked, or did not answer with a signature."""


class DeviceUnreachable(DeviceChannelError):
    """The device did not answer before the timeout."""


class DeviceDeclined(DeviceChannelError):
    """The person declined the approval on the device."""


class DeviceMalformed(DeviceChannelError):
    """The device answered with something that is not a device signature."""


@dataclass(frozen=True)
class DeviceApproval:
    """The whole request that crosses to the device.

    ``amount`` and ``min_out`` keep the approval's exact ``Decimal`` value; the JSON
    encoder spells them canonically. ``payload`` is the only bytes in the message and is
    the transaction the signature must cover.
    """

    handle_id: str
    chain: str
    cluster: str
    mint: str
    side: str
    amount: Decimal
    min_out: Decimal
    recipient: str
    program_id: str
    idempotency_key: str
    approval_digest: str
    payload_digest: str
    payload: bytes

    @classmethod
    def from_prepared(
        cls, handle_id: str, prepared: PreparedTransaction, approved: ApprovedIntent
    ) -> DeviceApproval:
        return cls(
            handle_id=handle_id,
            chain=approved.chain,
            cluster=approved.cluster,
            mint=approved.mint,
            side=approved.side,
            amount=approved.amount,
            min_out=approved.min_out,
            recipient=approved.recipient,
            program_id=approved.program_id,
            idempotency_key=approved.idempotency_key,
            approval_digest=approved.digest,
            payload_digest=prepared.payload_digest,
            payload=prepared.raw,
        )

    def to_dict(self) -> dict[str, Any]:
        """The wire form: canonical decimals, base64 bytes, no key-shaped field."""
        return {
            "handle_id": self.handle_id,
            "chain": self.chain,
            "cluster": self.cluster,
            "mint": self.mint,
            "side": self.side,
            "amount": format(self.amount, "f"),
            "min_out": format(self.min_out, "f"),
            "recipient": self.recipient,
            "program_id": self.program_id,
            "idempotency_key": self.idempotency_key,
            "approval_digest": self.approval_digest,
            "payload_digest": self.payload_digest,
            "payload": base64.b64encode(self.payload).decode("ascii"),
        }


@dataclass(frozen=True)
class DeviceSignature:
    """What a device returns: a signature, its key's fingerprint and the digests it saw."""

    signature: bytes
    fingerprint: str
    approval_digest: str
    payload_digest: str

    @classmethod
    def from_dict(cls, answer: dict[str, Any]) -> DeviceSignature:
        try:
            signature = base64.b64decode(str(answer["signature"]), validate=True)
            return cls(
                signature=signature,
                fingerprint=str(answer["fingerprint"]),
                approval_digest=str(answer["approval_digest"]),
                payload_digest=str(answer["payload_digest"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise DeviceMalformed("the device answer is not a device signature") from exc


@runtime_checkable
class DeviceChannel(Protocol):
    """The one call into the owner's wallet. Implementations own the wire detail."""

    def request_approval(self, approval: DeviceApproval) -> DeviceSignature: ...


# ``post`` is the HTTP detail: url, body, timeout -> (status, body). It is a parameter so
# a transport can be exercised without a socket and a deployment can supply its own.
PostJson = Callable[[str, bytes, float], tuple[int, bytes]]


def _post_json(url: str, body: bytes, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:  # noqa: S310 - the channel refuses a non-https relay
            return answer.status, answer.read(MAX_DEVICE_BODY_BYTES + 1)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(MAX_DEVICE_BODY_BYTES + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise DeviceUnreachable("the device did not answer") from exc


@dataclass(frozen=True)
class HttpDeviceChannel:
    """A device reached over the owner's local relay.

    The URL is the relay's, supplied by the owner; this class never reads or writes a key
    file. A refusal status means the person did not approve; a transport error means the
    device is unreachable; anything else that is not a well-formed signature is malformed.
    """

    url: str
    timeout_seconds: float = 30.0
    post: PostJson = _post_json

    def __post_init__(self) -> None:
        """Refuse a relay that would carry the approval in cleartext.

        A loopback relay is the owner's own machine and may speak ``http``; anything else
        must be ``https``, because the request names the mint, the amount, the recipient
        and the transaction bytes.
        """
        parts = urlsplit(self.url)
        if parts.scheme == "https":
            return
        if parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost", "::1"}:
            return
        raise ValueError("a device relay must use https (http is allowed only on loopback)")

    def request_approval(self, approval: DeviceApproval) -> DeviceSignature:
        body = json.dumps(approval.to_dict(), sort_keys=True, separators=(",", ":")).encode()
        try:
            status, raw = self.post(self.url, body, self.timeout_seconds)
        except DeviceChannelError:
            raise
        except Exception as exc:  # noqa: BLE001 - a broken relay is an unreachable device
            raise DeviceUnreachable("the device did not answer") from exc
        if status in (401, 403, 409, 423):
            raise DeviceDeclined("the person declined the approval on the device")
        if status < 200 or status >= 300:
            raise DeviceMalformed(f"the device relay answered HTTP {status}")
        if len(raw) > MAX_DEVICE_BODY_BYTES:
            raise DeviceMalformed("the device answer is larger than the channel accepts")
        try:
            answer = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DeviceMalformed("the device answer is not JSON") from exc
        if not isinstance(answer, dict):
            raise DeviceMalformed("the device answer is not an object")
        return DeviceSignature.from_dict(answer)


@dataclass(frozen=True)
class DeviceSigner:
    """A :class:`~ezchain_core.vault.VaultBackedSigner` over the owner's device.

    The pipeline sees the usual signer contract; this class binds the approval to the
    decoded bytes before the device is contacted, then refuses an answer that is not for
    this handle and these bytes. The handle carries the owner, so a caller cannot name a
    different principal than the order was priced for.
    """

    handle: KeyHandle
    channel: DeviceChannel

    def sign(self, prepared: PreparedTransaction, approved: ApprovedIntent) -> SignedTransaction:
        if not self.handle.signable:
            raise SigningRefused(VAULT_WATCH_ONLY)
        if not approved.actor or approved.actor != self.handle.owner:
            raise SigningRefused(CUSTODY_OWNER_MISMATCH)
        if approved.chain != self.handle.chain:
            raise SigningRefused(TRANSACTION_APPROVAL_MISMATCH)
        code = verify_prepared_transaction(prepared, approved)
        if code is not None:
            raise SigningRefused(code)
        request = DeviceApproval.from_prepared(self.handle.handle_id, prepared, approved)
        try:
            answer = self.channel.request_approval(request)
        except DeviceDeclined:
            raise SigningRefused(VAULT_APPROVAL_DENIED) from None
        except DeviceChannelError:
            raise SigningRefused(VAULT_UNREACHABLE) from None
        except Exception:  # noqa: BLE001 - any broken channel is a refusal, not a crash
            raise SigningRefused(VAULT_UNREACHABLE) from None
        if answer.fingerprint != self.handle.fingerprint:
            raise SigningRefused(VAULT_SIGN_FAILED)
        if answer.approval_digest != approved.digest:
            raise SigningRefused(TRANSACTION_APPROVAL_MISMATCH)
        if answer.payload_digest != prepared.payload_digest:
            raise SigningRefused(TRANSACTION_DIGEST_MISMATCH)
        if not answer.signature or len(answer.signature) > MAX_SIGNATURE_BYTES:
            raise SigningRefused(VAULT_SIGN_FAILED)
        try:
            return SignedTransaction(
                raw=prepared.raw,
                signature=answer.signature,
                approved=approved,
                payload_digest=prepared.payload_digest,
            )
        except ValueError:
            raise SigningRefused(VAULT_SIGN_FAILED) from None


__all__ = [
    "DeviceApproval",
    "DeviceChannel",
    "DeviceChannelError",
    "DeviceDeclined",
    "DeviceMalformed",
    "DeviceSignature",
    "DeviceSigner",
    "DeviceUnreachable",
    "HttpDeviceChannel",
]
