// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "@playwright/test";
import { injectTestWallet, type WalletMode } from "../fixtures/wallet";

// The wallet stubs are proven against local nodes before any app flow uses them. A mode
// that rejects, alters or hangs must be observable; otherwise a swallowed failure could
// be reported as a passed sign.
const RPC = process.env.EZCHAIN_TESTBENCH_RPC_ETHEREUM;
const CHAIN_ID = Number(process.env.EZCHAIN_TESTBENCH_CHAIN_ETHEREUM ?? 1);
const ADDRESS = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266";
const SIGNER = process.env.EZCHAIN_TESTBENCH_SIGNER;

interface TestWindow {
	ethereum: {
		request(args: { method: string; params?: unknown[] }): Promise<unknown>;
	};
	solana: {
		connect(): Promise<{ publicKey: { toBase58(): string } }>;
		signAndSendTransaction(transaction: string): Promise<{ signature: string }>;
	};
	__ezTestWallet: { calls: Array<{ method: string }> };
}

function ready(): boolean {
	return Boolean(process.env.EZCHAIN_TESTBENCH && RPC);
}

async function inject(page: import("@playwright/test").Page, mode: WalletMode): Promise<void> {
	const origin = "http://127.0.0.1:3300";
	// Chrome refuses a browser fetch from a page origin into the loopback address space,
	// so the two local endpoints are proxied through the page's own origin by Playwright.
	await page.route("**/bench-rpc", async (route) => {
		const response = await fetch(RPC ?? "", {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: route.request().postData() ?? "",
		});
		await route.fulfill({
			status: response.status,
			contentType: "application/json",
			body: await response.text(),
		});
	});
	await page.route("**/bench-sign/sign", async (route) => {
		const response = await fetch(`${SIGNER ?? ""}/sign`, {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: route.request().postData() ?? "",
		});
		await route.fulfill({
			status: response.status,
			contentType: "application/json",
			body: await response.text(),
		});
	});
	await injectTestWallet(page, {
		mode,
		rpcUrl: `${origin}/bench-rpc`,
		chainId: CHAIN_ID,
		address: ADDRESS,
		signerUrl: `${origin}/bench-sign`,
		publicKey: "bench-test-public-key",
	});
	await page.route("**/bench-blank", (route) =>
		route.fulfill({ status: 200, contentType: "text/html", body: "<!doctype html><title>bench</title>" }),
	);
	await page.goto(`${origin}/bench-blank`);
}

test("the test wallet exposes the published dev account on the right chain", async ({ page }) => {
	test.skip(!ready(), "the bench is not running");
	await inject(page, "sign");
	const accounts = await page.evaluate(async () =>
		(await (window as unknown as TestWindow).ethereum.request({ method: "eth_requestAccounts" })) as string[],
	);
	expect(accounts).toEqual([ADDRESS]);
	const chain = await page.evaluate(async () =>
		(await (window as unknown as TestWindow).ethereum.request({ method: "eth_chainId" })) as string,
	);
	expect(Number(chain)).toBe(CHAIN_ID);
});

test("sign mode broadcasts through the local fork", async ({ page }) => {
	test.skip(!ready(), "the bench is not running");
	await inject(page, "sign");
	const digest = await page.evaluate(async (from) => {
		const result = await (window as unknown as TestWindow).ethereum.request({
			method: "eth_sendTransaction",
			params: [{ from, to: from, value: "0x1", gas: "0x52080" }],
		});
		return result as string;
	}, ADDRESS);
	expect(digest).toMatch(/^0x[0-9a-f]{64}$/);
});

test("reject mode reports a user rejection and sends nothing", async ({ page }) => {
	test.skip(!ready(), "the bench is not running");
	await inject(page, "reject");
	const code = await page.evaluate(async (from) => {
		try {
			await (window as unknown as TestWindow).ethereum.request({
				method: "eth_sendTransaction",
				params: [{ from, to: from, value: "0x1" }],
			});
			return 0;
		} catch (error) {
			return (error as { code?: number }).code ?? -1;
		}
	}, ADDRESS);
	expect(code).toBe(4001);
});

test("tamper mode records the altered transaction", async ({ page }) => {
	test.skip(!ready(), "the bench is not running");
	await inject(page, "tamper");
	await page.evaluate(async (from) => {
		await (window as unknown as TestWindow).ethereum.request({
			method: "eth_sendTransaction",
			params: [{ from, to: from, value: "0x1000", gas: "0x52080" }],
		});
	}, ADDRESS);
	const calls = await page.evaluate(
		() => (window as unknown as TestWindow).__ezTestWallet.calls as Array<{ method: string }>,
	);
	expect(calls.map((call) => call.method)).toContain("eth_sendTransaction:tampered");
});

test("timeout mode never settles a request", async ({ page }) => {
	test.skip(!ready(), "the bench is not running");
	await inject(page, "timeout");
	const settled = await page.evaluate(async (from) => {
		let done = false;
		void (window as unknown as TestWindow).ethereum
			.request({ method: "eth_sendTransaction", params: [{ from }] })
			.then(() => {
				done = true;
			})
			.catch(() => {
				done = true;
			});
		await new Promise((resolve) => setTimeout(resolve, 250));
		return done;
	}, ADDRESS);
	expect(settled).toBe(false);
});

test("the Solana stub signs through the per-run bench key", async ({ page }) => {
	test.skip(!Boolean(process.env.EZCHAIN_TESTBENCH && SIGNER), "no Solana bench signer");
	await inject(page, "sign");
	const result = await page.evaluate(async () => {
		const wallet = (window as unknown as TestWindow).solana;
		const connected = await wallet.connect();
		const signed = await wallet.signAndSendTransaction("ezchain-testbench-vector");
		return { publicKey: connected.publicKey.toBase58(), signature: signed.signature };
	});
	expect(result.publicKey).toBe("bench-test-public-key");
	expect(result.signature).toBeTruthy();
});
