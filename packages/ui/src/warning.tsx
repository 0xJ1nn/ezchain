// SPDX-License-Identifier: AGPL-3.0-or-later
// One Warning presentation for every choice finding, ported from the approved boards:
// the approval card's risk rows (agent.html, kit.js ezApprove) and the toast in
// components.css. The reason code and its message come from the server taxonomy; the UI
// never writes copy for a check. Passing a warning is the normal hold, not a dialog.

import type { ReactNode } from "react";

import styles from "./warning.module.css";

export interface WarningReason {
	code: string;
	message: string;
	detail?: unknown;
}

export function Warning({
	reason,
	variant = "row",
	aside,
}: {
	reason: WarningReason;
	variant?: "row" | "toast";
	aside?: ReactNode;
}) {
	if (variant === "toast") {
		return (
			<div className={styles.toast} role="status">
				<code className={styles.code}>{reason.code}</code>
				<div>
					<b>{reason.message}</b>
					<span>{reason.code}</span>
				</div>
			</div>
		);
	}
	return (
		<div className={styles.riskRow} role="status">
			<code className={styles.code}>{reason.code}</code>
			<span>{reason.message}</span>
			{aside !== undefined && <span className={styles.aside}>{aside}</span>}
		</div>
	);
}

export function WarningList<R extends WarningReason>({
	reasons,
	variant = "row",
	asideFor,
}: {
	reasons: R[];
	variant?: "row" | "toast";
	asideFor?: (reason: R) => ReactNode;
}) {
	if (reasons.length === 0) return null;
	return (
		<div className={variant === "row" ? styles.risk : styles.stack}>
			{reasons.map((reason, index) => (
				<Warning
					key={`${reason.code}-${index}`}
					reason={reason}
					variant={variant}
					aside={asideFor?.(reason)}
				/>
			))}
		</div>
	);
}
