// SPDX-License-Identifier: AGPL-3.0-or-later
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

export type TransactionLike = Readonly<{
  to: string;
  value: string;
  data: string;
  chainId: number;
  gas?: string;
  maxFeePerGas?: string;
  maxPriorityFeePerGas?: string;
  nonce?: number;
}>;

export type PreparedLike = Readonly<{
  chain: string;
  raw: string;
  payloadDigest: string;
  approvalDigest: string;
  transaction?: TransactionLike;
}>;

export type SignatureLike = Readonly<{
  raw: string;
  signature: string;
  payloadDigest: string;
  approvalDigest: string;
}>;

/** The EIP-1193 request: the user's wallet signs and sends the transaction itself. */
export type Eip1193SendRequest = Readonly<{
  method: "eth_sendTransaction";
  params: Array<{
    from: string;
    to: string;
    value: string;
    data: string;
    chainId: string;
    gas?: string;
    maxFeePerGas?: string;
    maxPriorityFeePerGas?: string;
    nonce?: string;
  }>;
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

/**
 * The EIP-1193 request the executor's transaction object becomes.
 *
 * MetaMask, Rabby and a WalletConnect session expose `eth_sendTransaction`, not
 * `eth_signTransaction`: the user's wallet signs and broadcasts. `from` is the account
 * the wallet already approved, never a key. Every field comes from the executor, so the
 * wallet is asked to send exactly the transaction it already simulated.
 */
export function evmSendTransactionRequest(
  prepared: PreparedLike,
  from: string,
): Eip1193SendRequest {
  if (!prepared.chain || !prepared.raw || !prepared.payloadDigest || !prepared.approvalDigest) {
    throw new WalletRequestError("WALLET_PREPARED_INCOMPLETE", "the prepared transaction is incomplete");
  }
  if (!from) {
    throw new WalletRequestError("WALLET_NO_ACCOUNT", "the wallet returned no account");
  }
  const transaction = prepared.transaction;
  if (transaction === undefined) {
    throw new WalletRequestError(
      "WALLET_REQUEST_UNSUPPORTED",
      "the executor did not build a transaction this wallet can send",
    );
  }
  if (!transaction.to || !transaction.data || transaction.chainId <= 0) {
    throw new WalletRequestError("WALLET_PREPARED_INCOMPLETE", "the transaction is incomplete");
  }
  const params: Eip1193SendRequest["params"][number] = {
    from,
    to: transaction.to,
    value: transaction.value,
    data: transaction.data,
    chainId: `0x${transaction.chainId.toString(16)}`,
  };
  if (transaction.gas !== undefined) params.gas = toQuantity(transaction.gas);
  if (transaction.maxFeePerGas !== undefined) params.maxFeePerGas = toQuantity(transaction.maxFeePerGas);
  if (transaction.maxPriorityFeePerGas !== undefined) {
    params.maxPriorityFeePerGas = toQuantity(transaction.maxPriorityFeePerGas);
  }
  if (transaction.nonce !== undefined) params.nonce = toQuantity(String(transaction.nonce));
  return { method: "eth_sendTransaction", params: [params] };
}

/** A decimal base-unit amount as the 0x quantity EIP-1193 expects. */
function toQuantity(value: string): string {
  if (!/^[0-9]+$/.test(value)) {
    throw new WalletRequestError("WALLET_PREPARED_INCOMPLETE", "a transaction amount is not an integer");
  }
  return `0x${BigInt(value).toString(16)}`;
}

/**
 * Verify a broadcast answer: the wallet returns a hash and the approval it acted on.
 * The chain is verified server-side; this layer only refuses a mismatched answer.
 */
export function verifyWalletBroadcast(
  answer: unknown,
  prepared: PreparedLike,
): { transactionHash: string; approvalDigest: string } {
  if (!isRecord(answer)) {
    throw new WalletRequestError("WALLET_BROADCAST_UNREADABLE", "the wallet returned no transaction hash");
  }
  for (const name of Object.keys(answer)) {
    if (KEY_FIELDS.has(name.toLowerCase())) {
      throw new WalletRequestError(
        "WALLET_KEY_MATERIAL_REFUSED",
        "the wallet returned key material; nothing was sent",
      );
    }
  }
  if (answer.approvalDigest !== prepared.approvalDigest) {
    throw new WalletRequestError(
      "WALLET_SIGNATURE_MISMATCH",
      "the wallet acted on another approval",
    );
  }
  const hash = answer.transactionHash;
  if (typeof hash !== "string" || !/^0x[0-9a-fA-F]{64}$/.test(hash)) {
    throw new WalletRequestError("WALLET_BROADCAST_UNREADABLE", "the wallet returned no transaction hash");
  }
  return { transactionHash: hash, approvalDigest: prepared.approvalDigest };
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
