// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

test("the API proxy rejects a cross-site mutation before injecting the token", async ({
	request,
}) => {
	const response = await request.post("/api/v1/system/kill-switch", {
		headers: {
			origin: "http://evil.example",
			"sec-fetch-site": "cross-site",
		},
		data: { active: true, reason: "csrf probe" },
	});

	expect(response.status()).toBe(403);
	const body = (await response.json()) as { detail?: { code?: string } };
	expect(body.detail?.code).toBe("CROSS_ORIGIN_DENIED");
});
