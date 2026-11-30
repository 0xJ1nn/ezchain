// The product version is injected at build time by next.config.ts, which reads the
// repository-root VERSION file — the same source the API probes use. There is no
// fallback literal: a bundle that cannot say which product it is must not guess.

const injected = process.env.EZCHAIN_PRODUCT_VERSION;

if (!injected) {
	throw new Error(
		"ezCHAIN product version is unavailable: EZCHAIN_PRODUCT_VERSION was not injected " +
			"from the VERSION file at build time",
	);
}

export const PRODUCT_VERSION: string = injected;
