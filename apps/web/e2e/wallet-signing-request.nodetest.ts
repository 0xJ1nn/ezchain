// SPDX-License-Identifier: AGPL-3.0-or-later
/** Node-native unit tests for the wallet request layer.

 * Run with `node --test --experimental-strip-types e2e/wallet-signing-request.nodetest.ts`.
 * This file lives under `e2e` (excluded from the app's tsconfig) but is not a Playwright
 * spec: it opens no browser, holds no key and contacts no wallet. The `.nodetest.ts` name
 * keeps it out of Playwright's default `*.test.ts` / `*.spec.ts` match.
 */

import test from "node:test";
import assert from "node:assert/strict";

const requests = await import("../lib/wallet/signing-request.ts");
const types = await import("../lib/wallet/types.ts");

const RAW = types.encodeSignature(new Uint8Array([0xde, 0xad, 0xbe, 0xef]));
const TRANSACTION = {
  to: "0x00000000000000000000000000000000000000aa",
  value: "0",
  data: "0xdeadbeef",
  chainId: 8453,
  gas: "21000",
  maxFeePerGas: "1000000000",
  maxPriorityFeePerGas: "1000000000",
  nonce: 7,
};
const PREPARED = {
  chain: "base",
  raw: RAW,
  payloadDigest: "a".repeat(64),
  approvalDigest: "b".repeat(64),
  transaction: TRANSACTION,
};
const SIGNATURE = types.encodeSignature(new Uint8Array([1, 2, 3, 4]));

function goodAnswer(): Record<string, unknown> {
  return {
    raw: PREPARED.raw,
    signature: SIGNATURE,
    payloadDigest: PREPARED.payloadDigest,
    approvalDigest: PREPARED.approvalDigest,
  };
}

test("the EVM request sends the executor's transaction object from the approved account", () => {
  const request = requests.evmSendTransactionRequest(PREPARED, "0xAccount");
  assert.equal(request.method, "eth_sendTransaction");
  assert.equal(request.params.length, 1);
  const sent = request.params[0];
  assert.equal(sent.from, "0xAccount");
  assert.equal(sent.to, TRANSACTION.to);
  assert.equal(sent.value, "0");
  assert.equal(sent.data, "0xdeadbeef");
  assert.equal(sent.chainId, "0x2105");
  assert.equal(sent.gas, "0x5208");
  assert.equal(sent.maxFeePerGas, "0x3b9aca00");
  assert.equal(sent.maxPriorityFeePerGas, "0x3b9aca00");
  assert.equal(sent.nonce, "0x7");
});

test("an EVM request without a transaction object or account is refused", () => {
  assert.throws(
    () => requests.evmSendTransactionRequest({ ...PREPARED, transaction: undefined }, "0xAccount"),
    (error: { code?: string }) => error.code === "WALLET_REQUEST_UNSUPPORTED",
  );
  assert.throws(
    () => requests.evmSendTransactionRequest(PREPARED, ""),
    (error: { code?: string }) => error.code === "WALLET_NO_ACCOUNT",
  );
});

test("the Solana request still uses the wallet-standard signMessage feature", () => {
  const request = requests.solanaSigningRequest(PREPARED);
  assert.equal(request.method, "signMessage");
  assert.equal(request.feature, "solana:signMessage");
  assert.deepEqual(Array.from(request.message), [0xde, 0xad, 0xbe, 0xef]);
});

test("an incomplete prepared transaction cannot become a request", () => {
  assert.throws(
    () => requests.evmSendTransactionRequest({ ...PREPARED, raw: "" }, "0xAccount"),
    (error: { code?: string }) => error.code === "WALLET_PREPARED_INCOMPLETE",
  );
});

test("a verified answer carries only the four fields the executor accepts", () => {
  const answer = { ...goodAnswer(), extra: "TEST_ONLY_unused-field" };
  const verified = requests.verifyWalletSignature(answer, PREPARED);
  assert.deepEqual(Object.keys(verified).sort(), [
    "approvalDigest",
    "payloadDigest",
    "raw",
    "signature",
  ]);
  assert.equal(verified.signature, SIGNATURE);
});

test("an answer over other bytes or another approval is refused", () => {
  assert.throws(
    () => requests.verifyWalletSignature({ ...goodAnswer(), raw: types.encodeSignature(new Uint8Array([9])) }, PREPARED),
    (error: { code?: string }) => error.code === "WALLET_SIGNATURE_MISMATCH",
  );
  assert.throws(
    () => requests.verifyWalletSignature({ ...goodAnswer(), approvalDigest: "c".repeat(64) }, PREPARED),
    (error: { code?: string }) => error.code === "WALLET_SIGNATURE_MISMATCH",
  );
});

test("a wallet answer carrying key material is refused and never propagated", () => {
  for (const field of ["privateKey", "secretKey", "mnemonic", "seed"]) {
    assert.throws(
      () => requests.verifyWalletSignature({ ...goodAnswer(), [field]: "TEST_ONLY_KEY_vector" }, PREPARED),
      (error: { code?: string }) => error.code === "WALLET_KEY_MATERIAL_REFUSED",
    );
  }
});

test("an empty or non-string signature is refused", () => {
  for (const signature of ["", 42, undefined]) {
    assert.throws(
      () => requests.verifyWalletSignature({ ...goodAnswer(), signature }, PREPARED),
      (error: { code?: string }) => error.code === "WALLET_SIGNATURE_UNREADABLE",
    );
  }
});

test("a broadcast answer is the hash over the approval the executor prepared", () => {
  const hash = `0x${"c".repeat(64)}`;
  const verified = requests.verifyWalletBroadcast(
    { transactionHash: hash, approvalDigest: PREPARED.approvalDigest },
    PREPARED,
  );
  assert.equal(verified.transactionHash, hash);
});

test("a broadcast answer for another approval, or without a hash, is refused", () => {
  const hash = `0x${"c".repeat(64)}`;
  assert.throws(
    () => requests.verifyWalletBroadcast({ transactionHash: hash, approvalDigest: "d".repeat(64) }, PREPARED),
    (error: { code?: string }) => error.code === "WALLET_SIGNATURE_MISMATCH",
  );
  assert.throws(
    () => requests.verifyWalletBroadcast({ transactionHash: "0x12", approvalDigest: PREPARED.approvalDigest }, PREPARED),
    (error: { code?: string }) => error.code === "WALLET_BROADCAST_UNREADABLE",
  );
});
