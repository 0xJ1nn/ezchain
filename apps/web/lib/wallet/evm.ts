/** EVM wallet connectors behind EIP-1193.

 * MetaMask, Rabby and a WalletConnect session all expose an EIP-1193 `request` method; the
 * host injects that provider so this module adds no wallet dependency and sees no key.
 * Signing uses `eth_signTransaction`, which returns signed bytes without broadcasting. A
 * provider that cannot sign without sending refuses with a typed code, because a
 * broadcast here would bypass the executor's simulation and journal checks.
 */

import {
  assertPrepared,
  encodeSignature,
  WalletConnectorError,
  type WalletConnector,
  type WalletPrepared,
  type WalletSignature,
} from "./types";
import {
  evmSigningRequest,
  verifyWalletSignature,
  WalletRequestError,
} from "./signing-request";

/** The narrow part of EIP-1193 this flow uses. */
export interface Eip1193Provider {
  request(args: { method: string; params?: unknown[] }): Promise<unknown>;
}

/** Convert a hex string from the wallet to bytes without trusting its casing. */
function hexBytes(value: unknown): Uint8Array {
  if (typeof value !== "string" || !/^0x[0-9a-fA-F]*$/.test(value) || value.length % 2 !== 0) {
    throw new WalletConnectorError("WALLET_SIGNATURE_UNREADABLE", "the wallet returned no hex signature");
  }
  const body = value.slice(2);
  const out = new Uint8Array(body.length / 2);
  for (let i = 0; i < out.length; i += 1) out[i] = Number.parseInt(body.slice(i * 2, i * 2 + 2), 16);
  return out;
}

/** The wallet boundary keeps one error class; the request layer's codes are preserved. */
function asConnectorError(error: unknown): WalletConnectorError {
  if (error instanceof WalletRequestError) return new WalletConnectorError(error.code, error.message);
  return new WalletConnectorError("WALLET_SIGNATURE_UNREADABLE", "the wallet answer was unreadable");
}

/** EIP-1193 connector for an injected extension or an injected WalletConnect provider. */
export class Eip1193Connector implements WalletConnector {
  readonly id: string;
  readonly family = "evm" as const;

  constructor(
    id: string,
    private readonly provider: Eip1193Provider,
  ) {
    if (typeof provider?.request !== "function") {
      throw new WalletConnectorError("WALLET_PROVIDER_MISSING", "no EIP-1193 provider was supplied");
    }
    this.id = id;
  }

  async connect(): Promise<string> {
    const accounts = await this.provider.request({ method: "eth_requestAccounts" });
    if (!Array.isArray(accounts) || typeof accounts[0] !== "string" || !accounts[0]) {
      throw new WalletConnectorError("WALLET_NO_ACCOUNT", "the wallet returned no account");
    }
    return accounts[0];
  }

  async sign(prepared: WalletPrepared): Promise<WalletSignature> {
    assertPrepared(prepared);
    const request = evmSigningRequest(prepared, await this.connect());
    let signed: unknown;
    try {
      signed = await this.provider.request(request);
    } catch (error) {
      if (error instanceof WalletRequestError) throw asConnectorError(error);
      throw new WalletConnectorError(
        "WALLET_SIGN_UNSUPPORTED",
        "this wallet cannot sign without broadcasting; no signature was sent",
      );
    }
    if (typeof signed !== "string") {
      throw new WalletConnectorError("WALLET_SIGNATURE_UNREADABLE", "the wallet returned no signed bytes");
    }
    // The signature is the signed transaction's wire bytes. The executor re-checks the
    // approval fields from those bytes; this layer only transports them.
    try {
      return verifyWalletSignature(
        {
          raw: prepared.raw,
          signature: encodeSignature(hexBytes(signed)),
          payloadDigest: prepared.payloadDigest,
          approvalDigest: prepared.approvalDigest,
        },
        prepared,
      );
    } catch (error) {
      throw asConnectorError(error);
    }
  }

  async disconnect(): Promise<void> {
    // EIP-1193 has no standard disconnect; the host clears its own session.
  }
}

/** WalletConnect is an EIP-1193 provider supplied by the host, not a key store here. */
export class WalletConnectConnector extends Eip1193Connector {
  constructor(provider: Eip1193Provider) {
    super("walletconnect", provider);
  }
}
