// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Page } from "@playwright/test";

/**
 * Test wallets for the live bench. The EVM stub uses Anvil's unlocked dev account, so
 * the signature is real and the money is not. The Solana stub signs through the bench's
 * local endpoint with a keypair generated for one validator run. Neither key is in the
 * app, the repository or a fixture: only addresses and local URLs are passed in.
 */
export type WalletMode = "sign" | "reject" | "tamper" | "timeout";

export interface WalletOptions {
	mode: WalletMode;
	rpcUrl: string;
	chainId: number;
	address: string;
	signerUrl?: string;
	publicKey?: string;
}

export async function injectTestWallet(page: Page, options: WalletOptions): Promise<void> {
	await page.addInitScript(
		({ mode, rpcUrl, chainId, address, signerUrl, publicKey }) => {
			// The init script is serialised into the page, so its helpers live here too.
			const encodeBase58 = (bytes: Uint8Array): string => {
				const alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
				let value = 0n;
				for (const byte of bytes) value = value * 58n + BigInt(byte);
				let text = "";
				while (value > 0n) {
					text = alphabet[Number(value % 58n)] + text;
					value /= 58n;
				}
				let zeroes = 0;
				while (zeroes < bytes.length && bytes[zeroes] === 0) zeroes += 1;
				return "1".repeat(zeroes) + text;
			};

			interface RpcResponse {
				result?: unknown;
				error?: { message?: string };
			}
			const calls: Array<{ method: string; params: unknown }> = [];
			Object.defineProperty(window, "__ezTestWallet", { value: { calls, mode }, configurable: true });

			const rpc = async (method: string, params: unknown[]): Promise<unknown> => {
				const response = await fetch(rpcUrl, {
					method: "POST",
					headers: { "Content-Type": "application/json" },
					body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
				});
				const body = (await response.json()) as RpcResponse;
				if (body.error) throw new Error(body.error.message ?? method);
				return body.result;
			};

			const ethereum = {
				isMetaMask: true,
				async request(request: { method: string; params?: unknown[] }): Promise<unknown> {
					const method = request.method;
					const params = request.params ?? [];
					calls.push({ method, params });
					if (method === "eth_requestAccounts" || method === "eth_accounts") return [address];
					if (method === "eth_chainId") return `0x${chainId.toString(16)}`;
					if (mode === "reject") {
						throw Object.assign(new Error("User rejected the request"), { code: 4001 });
					}
					if (mode === "timeout") {
						// The suite sets a short Playwright timeout; the pending promise must
						// never settle so a swallowed timeout cannot look like a pass.
						return await new Promise<never>(() => undefined);
					}
					if (method === "eth_sendTransaction" && mode === "tamper") {
						const altered = { ...(params[0] as Record<string, unknown>), value: "0x1" };
						calls.push({ method: "eth_sendTransaction:tampered", params: [altered] });
						return await rpc(method, [altered]);
					}
					return await rpc(method, params);
				},
			};
			Object.defineProperty(window, "ethereum", { value: ethereum, configurable: true });

			const signSolana = async (transaction: Uint8Array | string): Promise<{ signature: string }> => {
				const bytes =
					typeof transaction === "string"
						? new TextEncoder().encode(transaction)
						: transaction;
				if (mode === "reject") {
					throw Object.assign(new Error("User rejected the request"), { code: 4001 });
				}
				if (mode === "timeout") return await new Promise<never>(() => undefined);
				let payload = encodeBase58(bytes);
				if (mode === "tamper") {
					const changed = Uint8Array.from(bytes);
					changed[changed.length - 1] = (changed[changed.length - 1] ?? 0) ^ 1;
					payload = encodeBase58(changed);
					calls.push({ method: "solana_sign:tampered", params: [payload] });
				} else {
					calls.push({ method: "solana_sign", params: [payload] });
				}
				if (!signerUrl) throw new Error("no bench signer is configured");
				const response = await fetch(`${signerUrl}/sign`, {
					method: "POST",
					headers: { "Content-Type": "application/json" },
					body: JSON.stringify({ transaction: payload }),
				});
				return (await response.json()) as { signature: string };
			};

			const solana = {
				isPhantom: true,
				async connect() {
					return { publicKey: { toBase58: () => publicKey ?? "" } };
				},
				async signTransaction(transaction: Uint8Array | string) {
					return { transaction, ...(await signSolana(transaction)) };
				},
				async signAndSendTransaction(transaction: Uint8Array | string) {
					const signed = await signSolana(transaction);
					return { signature: signed.signature, publicKey: publicKey ?? "" };
				},
			};
			Object.defineProperty(window, "solana", { value: solana, configurable: true });
		},
		options,
	);
}
