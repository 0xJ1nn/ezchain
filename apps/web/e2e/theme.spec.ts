// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

test.use({ colorScheme: "dark" });

test("default dark on load, toggle to light persists on reload", async ({ page }) => {
	await page.goto("/");
	await expect(page.getByText("Fixture preview", { exact: true })).toBeVisible();
	await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
	// Brand canvas: bg-0 #05060b in the graphite theme.
	await expect(page.locator("body")).toHaveCSS("background-color", "rgb(5, 6, 11)");

	await page.getByRole("button", { name: "Account menu" }).click();
	const toggle = page.locator("header.topbar [data-theme-toggle]");
	await expect(toggle).toBeVisible();
	await expect(toggle).toHaveAttribute("aria-label", "Switch to light theme");
	await page.screenshot({ path: ".shots/theme-dark-1440.png" });

	await toggle.click();
	await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
	// Brand canvas: bg-0 #eef1f8 in the paper theme.
	await expect(page.locator("body")).toHaveCSS("background-color", "rgb(238, 241, 248)");
	await expect(toggle).toHaveAttribute("aria-label", "Switch to dark theme");
	await expect
		.poll(() => page.evaluate(() => window.localStorage.getItem("ezchain.theme")))
		.toBe("light");

	await page.reload();
	await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
	// Brand canvas: bg-0 #eef1f8 in the paper theme.
	await expect(page.locator("body")).toHaveCSS("background-color", "rgb(238, 241, 248)");
	await page.screenshot({ path: ".shots/theme-light-1440.png" });

	await page.getByRole("button", { name: "Account menu" }).click();
	await page.locator("header.topbar [data-theme-toggle]").click();
	await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
	await page.reload();
	await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("with no stored choice a light system starts light", async ({ page }) => {
	await page.emulateMedia({ colorScheme: "light" });
	await page.goto("/");
	await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
});
