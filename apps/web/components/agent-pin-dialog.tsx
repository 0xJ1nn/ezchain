// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The board's one PIN dialog (app.html "Set a PIN" / "Turn on Bypass?"): a scrim,
// a plain card, a masked 4-6 digit field and one held key. The PIN lives in this
// component's state only; it is cleared after every attempt and never rendered
// back from the server.

import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./brand/icon";
import { HoldButton, type ButtonVariant } from "./ui-hold";

export interface PinDialogReason {
	code: string;
	message: string;
}

export function AgentPinDialog({
	title,
	warn = false,
	intro,
	pinLabel,
	action,
	variant = "primary",
	showPin = true,
	onConfirm,
	onClose,
}: {
	title: string;
	warn?: boolean;
	intro: ReactNode;
	pinLabel: string;
	action: string;
	variant?: ButtonVariant;
	showPin?: boolean;
	/** Resolve to null when the caller handled the outcome (usually by closing),
	    or to the API's reason so the dialog stays open and shows it. */
	onConfirm: (pin: string) => Promise<PinDialogReason | null>;
	onClose: () => void;
}) {
	const [pin, setPin] = useState("");
	const [reason, setReason] = useState<PinDialogReason | null>(null);
	const [pending, setPending] = useState(false);
	const [attempt, setAttempt] = useState(0);
	const field = useRef<HTMLInputElement | null>(null);
	const titleId = useId();

	useEffect(() => {
		field.current?.focus();
	}, []);

	useEffect(() => {
		function onKey(event: KeyboardEvent) {
			if (event.key !== "Escape") return;
			event.preventDefault();
			onClose();
		}
		document.addEventListener("keydown", onKey);
		return () => document.removeEventListener("keydown", onKey);
	}, [onClose]);

	async function confirm() {
		if (pending) return;
		setPending(true);
		setReason(null);
		try {
			const failure = await onConfirm(pin);
			if (failure) {
				setReason(failure);
				setPin("");
				// A hold that just fired stays "Filled" for a moment; remounting it
				// gives the next try a fresh 650 ms key instead of a done button.
				setAttempt((current) => current + 1);
			}
		} finally {
			setPending(false);
		}
	}

	return typeof document === "undefined"
		? null
		: createPortal(
				<div
					className="scrim"
					onClick={(event) => {
						if (event.target === event.currentTarget) onClose();
					}}
				>
					<section
						className={`dlg${warn ? " warn" : ""}`}
						role="dialog"
						aria-modal="true"
						aria-labelledby={titleId}
					>
						<header className="dh">
							<h2 id={titleId}>{title}</h2>
							<button
								type="button"
								className="btn ghost icon sm"
								aria-label="Close"
								onClick={onClose}
							>
								<Icon name="close" size={16} />
							</button>
						</header>
						<div className="db">
							{intro}
							{showPin && (
								<label className="field">
									<span className="label">{pinLabel}</span>
									<input
										ref={field}
										className="input mono pin-input"
										type="password"
										inputMode="numeric"
										autoComplete="off"
										maxLength={6}
										pattern="[0-9]{4,6}"
										value={pin}
										onChange={(event) =>
											setPin(event.target.value.replace(/\D/g, "").slice(0, 6))
										}
										aria-label={pinLabel}
									/>
								</label>
							)}
							{reason && (
								<div className="note err" role="alert">
									{reason.code}: {reason.message}
								</div>
							)}
						</div>
						<footer className="df">
							<HoldButton
								key={attempt}
								variant={variant}
								size="lg"
								block
								disabled={pending}
								onConfirm={confirm}
							>
								{action}
							</HoldButton>
						</footer>
					</section>
				</div>,
				document.body,
			);
}
