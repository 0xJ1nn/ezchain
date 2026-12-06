// SPDX-License-Identifier: AGPL-3.0-or-later
import { FlatCompat } from "@eslint/eslintrc";

const compat = new FlatCompat({ baseDirectory: import.meta.dirname });

const config = [
	...compat.extends("next/core-web-vitals", "next/typescript"),
	{
		ignores: [
			".next/**",
			"node_modules/**",
			"playwright-report/**",
			"test-results/**",
			"next-env.d.ts",
		],
	},
];

export default config;
