/** Wallet connectors are slots: the host chooses one, the order flow does not. */

export {
  evmSigningRequest,
  solanaSigningRequest,
  verifyWalletSignature,
  WalletRequestError,
  type Eip1193SigningRequest,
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
  type WalletConnector,
  type WalletFamily,
  type WalletPrepared,
  type WalletSignature,
} from "./types";
