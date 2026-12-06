// SPDX-License-Identifier: AGPL-3.0-or-later
/** Wallet connectors are slots: the host chooses one, the order flow does not. */

export {
  evmSendTransactionRequest,
  solanaSigningRequest,
  verifyWalletBroadcast,
  verifyWalletSignature,
  WalletRequestError,
  type Eip1193SendRequest,
  type PreparedLike,
  type SignatureLike,
  type SolanaSigningRequest,
} from "./signing-request";

export { Eip1193Connector, WalletConnectConnector, type Eip1193Provider } from "./evm";
export { SolanaWalletConnector, type SolanaWallet } from "./solana";
export {
  assertPrepared,
  decodePrepared,
  encodeSignature,
  WalletConnectorError,
  type WalletBroadcast,
  type WalletConnector,
  type WalletFamily,
  type WalletPrepared,
  type WalletSignature,
  type WalletTransaction,
} from "./types";
