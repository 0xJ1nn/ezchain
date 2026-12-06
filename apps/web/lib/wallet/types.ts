// SPDX-License-Identifier: AGPL-3.0-or-later
/** The wallet boundary used by the user-signed order flow.

 * The browser never holds a key. A connector calls the user's wallet, which returns a
 * signature over the exact bytes the executor prepared and simulated. Anything the wallet
 * cannot do is a typed refusal, never a fallback to another signing method.
 */

export type WalletFamily = "evm" | "svm";

/** The transaction object a wallet signs and broadcasts itself (EIP-1193). */
export type WalletTransaction = {
  to: string;
  value: string;
  data: string;
  chainId: number;
  gas?: string;
  maxFeePerGas?: string;
  maxPriorityFeePerGas?: string;
  nonce?: number;
};

/** Bytes are base64 so they survive a JSON API round-trip unchanged. */
export type WalletPrepared = {
  chain: string;
  raw: string;
  payloadDigest: string;
  approvalDigest: string;
  /** Present when the wallet, not the executor, sends the transaction. */
  transaction?: WalletTransaction;
};

/** The wallet already broadcast; it returns the hash and the approval it acted on. */
export type WalletBroadcast = {
  transactionHash: string;
  approvalDigest: string;
};

export type WalletSignature = {
  raw: string;
  signature: string;
  payloadDigest: string;
  approvalDigest: string;
};

export class WalletConnectorError extends Error {
  readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = "WalletConnectorError";
    this.code = code;
  }
}

/** One wallet connector. The host injects a provider; this module holds no key. */
export interface WalletConnector {
  readonly id: string;
  readonly family: WalletFamily;
  /** The address the user approved, or a typed refusal when no account is available. */
  connect(): Promise<string>;
  /** Sign the prepared bytes and return only the signature plus its identities. */
  sign(prepared: WalletPrepared): Promise<WalletSignature>;
  /**
   * Send the prepared transaction from the user's wallet and return its hash. Only a
   * connector whose prepared transaction is present implements this; the executor reads
   * the chain back and verifies it before anything is journaled.
   */
  send?(prepared: WalletPrepared): Promise<WalletBroadcast>;
  disconnect(): Promise<void>;
}

export function decodePrepared(raw: string): Uint8Array {
  if (typeof atob !== "function") {
    throw new WalletConnectorError("WALLET_BYTES_UNREADABLE", "base64 is unavailable");
  }
  let binary: string;
  try {
    binary = atob(raw);
  } catch {
    throw new WalletConnectorError("WALLET_BYTES_UNREADABLE", "the prepared bytes are not base64");
  }
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) out[i] = binary.charCodeAt(i);
  return out;
}

export function encodeSignature(signature: Uint8Array): string {
  let binary = "";
  for (const byte of signature) binary += String.fromCharCode(byte);
  return btoa(binary);
}

export function assertPrepared(prepared: WalletPrepared): void {
  if (!prepared.chain || !prepared.raw || !prepared.payloadDigest || !prepared.approvalDigest) {
    throw new WalletConnectorError("WALLET_PREPARED_INCOMPLETE", "the prepared transaction is incomplete");
  }
}
