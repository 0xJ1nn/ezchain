// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// One metadata read per token, shared by every table that shows the columns. The reads
// run four at a time, keep a short-lived browser cache and report a per-token reason
// instead of dropping a row: a token the feed has not indexed yet still renders its
// price from the market row, with an em dash and the reason where metadata is missing.

import { useEffect, useState } from "react";

import { getTokenMetadata, type TokenMetadata } from "@/lib/api";

const MAX_CONCURRENT = 4;
const CACHE_TTL_MS = 60_000;

interface CacheEntry {
	metadata: TokenMetadata;
	at: number;
}

const cache = new Map<string, CacheEntry>();

export function metadataKey(chain: string, address: string): string {
	return `${chain.toLowerCase()}:${address.toLowerCase()}`;
}

export interface MetadataRowsState {
	metadata: Map<string, TokenMetadata>;
	errors: Map<string, string>;
	pending: boolean;
}

export function useTokenMetadata(
	entries: readonly { chain: string; address: string }[],
): MetadataRowsState {
	const signature = entries
		.map((entry) => metadataKey(entry.chain, entry.address))
		.sort()
		.join("|");
	const [state, setState] = useState<MetadataRowsState>(() => ({
		metadata: new Map(),
		errors: new Map(),
		pending: false,
	}));

	useEffect(() => {
		const wanted = signature === "" ? [] : signature.split("|");
		if (wanted.length === 0) {
			setState({ metadata: new Map(), errors: new Map(), pending: false });
			return;
		}
		let active = true;
		const now = Date.now();
		const fresh = new Map<string, TokenMetadata>();
		for (const key of wanted) {
			const hit = cache.get(key);
			if (hit && now - hit.at < CACHE_TTL_MS) fresh.set(key, hit.metadata);
		}
		setState({ metadata: fresh, errors: new Map(), pending: fresh.size < wanted.length });

		const missing = wanted.filter((key) => !fresh.has(key));
		let next = 0;
		async function worker() {
			while (active && next < missing.length) {
				const key = missing[next]!;
				next += 1;
				const separator = key.indexOf(":");
				const chain = key.slice(0, separator);
				const address = key.slice(separator + 1);
				try {
					const metadata = await getTokenMetadata(chain, address);
					cache.set(key, { metadata, at: Date.now() });
					if (!active) return;
					setState((current) => {
						const metadataRows = new Map(current.metadata);
						metadataRows.set(key, metadata);
						const errors = new Map(current.errors);
						errors.delete(key);
						return {
							metadata: metadataRows,
							errors,
							pending: metadataRows.size + errors.size < wanted.length,
						};
					});
				} catch (error) {
					if (!active) return;
					const code =
						error && typeof error === "object" && "code" in error
							? String((error as { code: unknown }).code)
							: "METADATA_UNAVAILABLE";
					setState((current) => {
						const errors = new Map(current.errors);
						errors.set(key, code);
						return {
							metadata: current.metadata,
							errors,
							pending: current.metadata.size + errors.size < wanted.length,
						};
					});
				}
			}
		}
		void Promise.all(
			Array.from({ length: Math.min(MAX_CONCURRENT, missing.length) }, () => worker()),
		);
		return () => {
			active = false;
		};
	}, [signature]);

	// Keep the map identity stable between renders of the same signature.
	return state;
}
