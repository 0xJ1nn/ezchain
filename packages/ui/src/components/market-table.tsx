// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";

/**
 * Shared table frame for market, movers and discovery rows. It renders the
 * caller's already formatted cells; sorting, filtering, stars and API reads
 * stay in the web app. Unknown values arrive as an em dash from the caller.
 */
export interface TableCell {
	node: ReactNode;
	className?: string;
	key?: string;
}

export function MarketTable({
	caption,
	label,
	columns,
	rows,
	empty,
	compact = false,
}: {
	caption: string;
	label: string;
	columns: readonly TableCell[];
	rows: ReadonlyArray<readonly TableCell[]>;
	empty?: ReactNode;
	compact?: boolean;
}) {
	return (
		<>
			<div className="table-wrap" tabIndex={0} role="region" aria-label={label}>
				<table className={`table${compact ? " compact" : ""}`}>
					<caption className="sr-only">{caption}</caption>
					<thead>
						<tr>
							{columns.map((column, index) => (
								<th scope="col" className={column.className} key={column.key ?? index}>
									{column.node}
								</th>
							))}
						</tr>
					</thead>
					<tbody>
						{rows.map((row, rowIndex) => (
							<tr key={rowIndex}>
								{row.map((cell, cellIndex) => (
									<td className={cell.className} key={cell.key ?? cellIndex}>
										{cell.node}
									</td>
								))}
							</tr>
						))}
					</tbody>
				</table>
			</div>
			{rows.length === 0 && empty}
		</>
	);
}
