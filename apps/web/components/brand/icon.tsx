// SPDX-License-Identifier: AGPL-3.0-or-later
import type { CSSProperties } from "react";

// Ionicons 7.4.0 outline/filled symbols exported unchanged from the brand board.
// No icon is drawn or invented in the app.
export function Icon({
	name,
	size = 20,
	className,
}: {
	name: string;
	size?: number;
	className?: string;
}) {
	return (
		<svg
			className={["ion", className].filter(Boolean).join(" ")}
			style={{ "--ion-size": `${size}px` } as CSSProperties}
			width={size}
			height={size}
			aria-hidden="true"
			focusable="false"
		>
			<use href={`/brand/ion.svg#${name}`} />
		</svg>
	);
}
