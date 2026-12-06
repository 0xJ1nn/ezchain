// SPDX-License-Identifier: AGPL-3.0-or-later
/** EVM wallet connectors behind EIP-1193.

 * MetaMask, Rabby and a WalletConnect session all expose an EIP-1193 `request` method; the
 * host injects that provider so this module adds no wallet dependency and sees no key.
 * They do not offer `eth_signTransaction`: the user's wallet signs and broadcasts with
 * `eth_sendTransaction`, over the transaction object the executor built from the simulated
 * approval, and returns its hash. The executor reads the chain back and compares
 * `from`/`to`/`value`/`data` before the journal books the fill, so this layer only
 * transports the request and the hash.
 */

import {
  assertPrepared,
  WalletConnectorError,
  type WalletBroadcast,
  type WalletConnector,
  type WalletPrepared,
  type WalletSignature,
} from "./types";
import {
  evmSendTransactionRequest,
  verifyWalletBroadcast,
  WalletRequestError,
} from "./signing-request";

/** The narrow part of EIP-1193 this flow uses. */
export interface Eip1193Provider {
  request(args: { method: string; params?: unknown[] }): Promise<unknown>;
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
    // No shipped EIP-1193 wallet exposes eth_signTransaction. Refusing here is the honest
    // answer: the host must call send(), which the executor verifies on-chain instead.
    assertPrepared(prepared);
    throw new WalletConnectorError(
      "WALLET_SIGN_UNSUPPORTED",
      "this wallet sends the transaction itself; call send()",
    );
  }

  async send(prepared: WalletPrepared): Promise<WalletBroadcast> {
    assertPrepared(prepared);
    const request = evmSendTransactionRequest(prepared, await this.connect());
    let transactionHash: unknown;
    try {
      transactionHash = await this.provider.request(request);
    } catch (error) {
      if (error instanceof WalletRequestError) throw asConnectorError(error);
      throw new WalletConnectorError(
        "WALLET_BROADCAST_REFUSED",
        "the wallet did not send the transaction",
      );
    }
    if (typeof transactionHash !== "string") {
      throw new WalletConnectorError(
        "WALLET_BROADCAST_UNREADABLE",
        "the wallet returned no transaction hash",
      );
    }
    try {
      return verifyWalletBroadcast(
        { transactionHash, approvalDigest: prepared.approvalDigest },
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
