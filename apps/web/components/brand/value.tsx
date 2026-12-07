// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";

// One home for a displayed number's provenance. Unknown is an em dash, never 0.
// The mode and the source's age are visible on hover and in the DOM for tests.
export function Value({
	label,
	value,
	mode,
	source,
	age,
	children,
}: {
	label: string;
	value: ReactNode;
	mode: string;
	source: string;
	age: string;
	children?: ReactNode;
}) {
	const unknown = value === null || value === undefined || value === "";
	return (
		<div
			className="kv"
			data-testid="valued-cell"
			data-mode={mode}
			data-source={source}
			data-age={age}
			title={`${mode} · ${source} · ${age}`}
		>
			<span className="label">{label}</span>
			<span className="v mono">{unknown ? "—" : value}</span>
			{children && <span className="sub">{children}</span>}
		</div>
	);
}
