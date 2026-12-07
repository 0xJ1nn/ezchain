// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";

/**
 * Presentational pre-trade cost sheet. The caller supplies already formatted
 * values from one server quote; this component does no arithmetic and never
 * calls an API. Unknown values arrive as an em dash and stay one.
 */
export interface CostLine {
	label: string;
	value: ReactNode;
	note: ReactNode;
}

export function CostSheet({
	lines,
	mode = "PAPER",
	testId = "cost-sheet",
}: {
	lines: readonly CostLine[];
	mode?: string;
	testId?: string;
}) {
	if (lines.length === 0) return null;
	return (
		<section data-testid={testId} aria-label="Pre-trade cost sheet">
			<div className="row mb-8">
				<span className="micro">Pre-trade cost sheet</span>
				<span style={{ flex: 1 }} />
				<span className="badge ghost">{mode}</span>
			</div>
			<table className="table compact mb-12">
				<tbody>
					{lines.map((line) => (
						<tr key={line.label}>
							<td className="muted">{line.label}</td>
							<td className="right">
								<span className="mono">{line.value}</span>
								<span className="sub">{line.note}</span>
							</td>
						</tr>
					))}
				</tbody>
			</table>
		</section>
	);
}
