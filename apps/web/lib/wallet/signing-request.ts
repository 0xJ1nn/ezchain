/** The exact signing requests the web may send, and the only shape it may accept back.

 * This module is deliberately self-contained: it has no imports, so it runs unchanged in
 * the browser bundle and in a plain Node test. It builds the EIP-1193 and wallet-standard
 * requests from the executor's prepared bytes, and it verifies the wallet's answer against
 * those bytes and digests. A response that carries anything key-shaped is refused and the
 * returned signature contains only the four fields the executor needs.
 *
 * The browser signs nothing itself and holds no key: it transports a request to the user's
 * wallet and transports a signature back.
 */

export type PreparedLike = Readonly<{
  chain: string;
  raw: string;
  payloadDigest: string;
  approvalDigest: string;
}>;

export type SignatureLike = Readonly<{
  raw: string;
  signature: string;
  payloadDigest: string;
  approvalDigest: string;
}>;

export type Eip1193SigningRequest = Readonly<{
  method: "eth_signTransaction";
  params: Array<{ from?: string; data: string }>;
}>;

export type SolanaSigningRequest = Readonly<{
  method: "signMessage";
  feature: "solana:signMessage";
  message: Uint8Array;
}>;

export class WalletRequestError extends Error {
  readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = "WalletRequestError";
    this.code = code;
  }
}

const KEY_FIELDS = new Set([
  "key",
  "privatekey",
  "secretkey",
  "secret",
  "seed",
  "mnemonic",
  "passphrase",
]);

function bytesFromBase64(value: unknown): Uint8Array {
  if (typeof value !== "string" || !value || typeof atob !== "function") {
    throw new WalletRequestError("WALLET_BYTES_UNREADABLE", "the prepared bytes are not base64");
  }
  let binary: string;
  try {
    binary = atob(value);
  } catch {
    throw new WalletRequestError("WALLET_BYTES_UNREADABLE", "the prepared bytes are not base64");
  }
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) out[i] = binary.charCodeAt(i);
  return out;
}

function toHex(bytes: Uint8Array): string {
  let out = "";
  for (const byte of bytes) out += byte.toString(16).padStart(2, "0");
  return out;
}

/** The EIP-1193 request. `from` is the account the wallet already approved, never a key. */
export function evmSigningRequest(prepared: PreparedLike, from?: string): Eip1193SigningRequest {
  if (!prepared.chain || !prepared.raw || !prepared.payloadDigest || !prepared.approvalDigest) {
    throw new WalletRequestError("WALLET_PREPARED_INCOMPLETE", "the prepared transaction is incomplete");
  }
  const transaction: { from?: string; data: string } = { data: `0x${toHex(bytesFromBase64(prepared.raw))}` };
  if (from) transaction.from = from;
  return { method: "eth_signTransaction", params: [transaction] };
}

/** The wallet-standard request: sign the executor's opaque bytes as a message. */
export function solanaSigningRequest(prepared: PreparedLike): SolanaSigningRequest {
  if (!prepared.chain || !prepared.raw || !prepared.payloadDigest || !prepared.approvalDigest) {
    throw new WalletRequestError("WALLET_PREPARED_INCOMPLETE", "the prepared transaction is incomplete");
  }
  return {
    method: "signMessage",
    feature: "solana:signMessage",
    message: bytesFromBase64(prepared.raw),
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Verify a wallet answer and return only the four fields the executor accepts.
 *
 * A key-shaped field is a refusal even when the rest of the answer is correct: the web
 * must never carry key material, and dropping it silently could hide a wallet that leaks.
 */
export function verifyWalletSignature(answer: unknown, prepared: PreparedLike): SignatureLike {
  if (!isRecord(answer)) {
    throw new WalletRequestError("WALLET_SIGNATURE_UNREADABLE", "the wallet returned no signature");
  }
  for (const name of Object.keys(answer)) {
    if (KEY_FIELDS.has(name.toLowerCase())) {
      throw new WalletRequestError(
        "WALLET_KEY_MATERIAL_REFUSED",
        "the wallet returned key material; nothing was sent",
      );
    }
  }
  const { raw, signature, payloadDigest, approvalDigest } = answer;
  if (
    raw !== prepared.raw ||
    payloadDigest !== prepared.payloadDigest ||
    approvalDigest !== prepared.approvalDigest
  ) {
    throw new WalletRequestError(
      "WALLET_SIGNATURE_MISMATCH",
      "the signature is not over the bytes and approval that were simulated",
    );
  }
  if (typeof signature !== "string" || signature.length === 0) {
    throw new WalletRequestError("WALLET_SIGNATURE_UNREADABLE", "the wallet returned no signature");
  }
  return {
    raw: String(raw),
    signature,
    payloadDigest: String(payloadDigest),
    approvalDigest: String(approvalDigest),
  };
}
