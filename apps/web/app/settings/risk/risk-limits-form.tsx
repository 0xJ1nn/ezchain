// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The person's own warn | stop control. A row is the approval card's risk row from the
// approved board; the segmented control is the board's `.seg` in two options. The agent's
// mode is read-only: the write body has no field that could lower it.

import { useState } from "react";

import { WarningList } from "@/components/warning";

import { RiskApiError, updateRiskModes, type RiskCheck, type RiskMode } from "./risk-api";
import styles from "./risk-limits-form.module.css";

const MODES: RiskMode[] = ["warn", "stop"];

export function RiskLimitsForm({ initial }: { initial: RiskCheck[] }) {
	const [checks, setChecks] = useState<RiskCheck[]>(initial);
	const [pending, setPending] = useState(false);
	const [error, setError] = useState<string | null>(null);
	const [notice, setNotice] = useState<string | null>(null);

	async function save() {
		if (pending) return;
		setPending(true);
		setError(null);
		setNotice(null);
		try {
			const modes = Object.fromEntries(checks.map((check) => [check.code, check.user_mode]));
			const result = await updateRiskModes(modes);
			setChecks(result.checks);
			setNotice("Saved. The agent's limits stay at stop.");
		} catch (caught) {
			const apiError = caught instanceof RiskApiError ? caught : null;
			setError(
				apiError
					? `${apiError.code}: ${apiError.message}`
					: caught instanceof Error
						? caught.message
						: "The risk-limit request failed.",
			);
		} finally {
			setPending(false);
		}
	}

	return (
		<div>
			{error && (
				<div className="note err mt-12" role="alert">
					{error}
				</div>
			)}
			{notice && (
				<div className="note ok mt-12" role="status">
					{notice}
				</div>
			)}
			<WarningList
				reasons={checks}
				asideFor={(check) => (
					<span className={styles.controls}>
						<span className={styles.seg} role="group" aria-label={`${check.code} mode for you`}>
							{MODES.map((mode) => (
								<button
									key={mode}
									type="button"
									className={check.user_mode === mode ? styles.on : styles.option}
									aria-pressed={check.user_mode === mode}
									onClick={() =>
										setChecks((current) =>
											current.map((row) =>
												row.code === check.code ? { ...row, user_mode: mode } : row,
											),
										)
									}
								>
									{mode}
								</button>
							))}
						</span>
						<span className={styles.agent}>agent: {check.agent_mode}</span>
					</span>
				)}
			/>
			<div className="mt-12">
				<button
					type="button"
					className="btn"
					data-testid="risk-limits-save"
					disabled={pending}
					onClick={save}
				>
					{pending ? "Saving…" : "Save limits"}
				</button>
			</div>
		</div>
	);
}
