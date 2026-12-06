// SPDX-License-Identifier: AGPL-3.0-or-later
/** Solana wallet-standard connector.

 * The wallet standard exposes `connect` and a `signMessage` feature; the host injects the
 * chosen wallet so this module needs no wallet SDK and never holds a seed. The executor's
 * prepared bytes are opaque to the browser: the wallet signs them as a message and the
 * executor re-verifies the approval from the bytes it gets back.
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
  solanaSigningRequest,
  verifyWalletSignature,
  WalletRequestError,
} from "./signing-request";

/** The narrow wallet-standard surface this flow uses. */
export interface SolanaWallet {
  readonly name: string;
  connect(options?: { onlyIfTrusted?: boolean }): Promise<{ publicKey: { toBase58(): string } }>;
  signMessage?(message: Uint8Array): Promise<{ signature: Uint8Array }>;
  disconnect?(): Promise<void>;
}

export class SolanaWalletConnector implements WalletConnector {
  readonly id: string;
  readonly family = "svm" as const;

  constructor(private readonly wallet: SolanaWallet) {
    if (typeof wallet?.connect !== "function" || !wallet.name) {
      throw new WalletConnectorError("WALLET_PROVIDER_MISSING", "no Solana wallet was supplied");
    }
    this.id = wallet.name;
  }

  async connect(): Promise<string> {
    const result = await this.wallet.connect();
    const address = result?.publicKey?.toBase58?.();
    if (!address) {
      throw new WalletConnectorError("WALLET_NO_ACCOUNT", "the wallet returned no address");
    }
    return address;
  }

  async sign(prepared: WalletPrepared): Promise<WalletSignature> {
    assertPrepared(prepared);
    const request = solanaSigningRequest(prepared);
    if (typeof this.wallet.signMessage !== "function") {
      throw new WalletConnectorError("WALLET_SIGN_UNSUPPORTED", "this wallet cannot sign messages");
    }
    const signed = await this.wallet.signMessage(request.message);
    if (!signed?.signature || signed.signature.length === 0) {
      throw new WalletConnectorError("WALLET_SIGNATURE_UNREADABLE", "the wallet returned no signature");
    }
    try {
      return verifyWalletSignature(
        {
          raw: prepared.raw,
          signature: encodeSignature(signed.signature),
          payloadDigest: prepared.payloadDigest,
          approvalDigest: prepared.approvalDigest,
        },
        prepared,
      );
    } catch (error) {
      if (error instanceof WalletRequestError) {
        throw new WalletConnectorError(error.code, error.message);
      }
      throw new WalletConnectorError("WALLET_SIGNATURE_UNREADABLE", "the wallet answer was unreadable");
    }
  }

  async disconnect(): Promise<void> {
    await this.wallet.disconnect?.();
  }
}
