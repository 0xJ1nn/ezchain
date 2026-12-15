// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The board's one PIN dialog (app.html "Set a PIN" / "Turn on Bypass?"): a scrim,
// a plain card, the board's four-box PIN entry and one held key. The PIN lives in
// this component's state only; it is cleared after every attempt and never
// rendered back from the server.

import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode, RefObject } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./brand/icon";
import { ConfirmButton } from "./confirm/confirm-button";
import type { ButtonVariant } from "./ui-hold";

export interface PinDialogReason {
	code: string;
	message: string;
}

// The board's PIN boxes (.pin span): four boxes at rest, each filled one drawn
// as the board's dot. A PIN may be five or six digits, so the row grows only
// when a longer PIN is typed; it never shrinks below the board's four. The real
// field sits invisibly over the boxes so typing, paste and the mobile numeric
// keyboard all work, and the digits are never painted as text.
function PinBoxes({
	value,
	onChange,
	label,
	ariaLabel,
	inputRef,
}: {
	value: string;
	onChange: (next: string) => void;
	label?: string;
	ariaLabel: string;
	inputRef: RefObject<HTMLInputElement | null>;
}) {
	const boxes = Math.max(4, value.length);
	return (
		<div className="pin-field">
			{label && <span className="label">{label}</span>}
			<div className="pin">
				<input
					ref={inputRef}
					className="pin-capture"
					type="password"
					inputMode="numeric"
					autoComplete="off"
					maxLength={6}
					pattern="[0-9]{4,6}"
					aria-label={ariaLabel}
					value={value}
					onChange={(event) =>
						onChange(event.target.value.replace(/\D/g, "").slice(0, 6))
					}
				/>
				{Array.from({ length: boxes }, (_, index) => (
					<span
						key={index}
						className={index < value.length ? "f" : undefined}
						aria-hidden="true"
					/>
				))}
			</div>
		</div>
	);
}

export function AgentPinDialog({
	title,
	warn = false,
	intro,
	pinLabel,
	showPinLabel = false,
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
	showPinLabel?: boolean;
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
								<PinBoxes
									value={pin}
									onChange={setPin}
									label={showPinLabel ? pinLabel : undefined}
									ariaLabel={pinLabel}
									inputRef={field}
								/>
							)}
							{reason && (
								<div className="note err" role="alert">
									{reason.code}: {reason.message}
								</div>
							)}
						</div>
						<footer className="df">
							<ConfirmButton
								key={attempt}
								label={action}
								variant={variant}
								size="lg"
								block
								disabled={pending}
								onConfirm={confirm}
							/>
						</footer>
					</section>
				</div>,
				document.body,
			);
}
