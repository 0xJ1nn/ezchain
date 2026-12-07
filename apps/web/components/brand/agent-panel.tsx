// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useRef, useState } from "react";
import { AgentPinDialog } from "@/components/agent-pin-dialog";
import {
	agentReason,
	getPermissionMode,
	getPinStatus,
	getRiskRails,
	setPermissionMode,
	type AgentModeState,
	type RiskRails,
} from "@/lib/agent-api";
import { usd0 } from "@/lib/format";
import { Icon } from "./icon";
import { Orb } from "./orb";

// The board's mode notes (agent.html "Permission and think mode" and app.html
// #pnote): one line per mode. The Auto cap is the API's own order limit, never a
// number copied from the board.
const MODES: Array<{ id: "ask" | "auto" | "bypass"; label: string }> = [
	{ id: "ask", label: "Ask" },
	{ id: "auto", label: "Auto · smart" },
	{ id: "bypass", label: "Bypass" },
];

const BYPASS_NOTE =
	"Bypass is on. The agent acts without asking, inside the hard risk rails.";

// A rail is named by the server's figure, or "unknown" when the read failed.
// Never a typed-in number and never zero for a value nobody sent.
function railMoney(value: string | null | undefined): string | null {
	if (!value) return null;
	const number = Number(value);
	return Number.isFinite(number) && number > 0 ? usd0(number) : null;
}

function bypassBody(rails: RiskRails | null, orderCap: string | null | undefined): string {
	const cap = railMoney(rails?.maxOrderUsd ?? orderCap);
	const daily = railMoney(rails?.maxDailyLossUsd);
	const position = railMoney(rails?.maxPositionUsd);
	const capPhrase = cap ? `a ${cap} order cap` : "an unknown order cap";
	const dailyPhrase = daily ? `the ${daily} daily loss stop` : "the unknown daily loss stop";
	const positionPhrase = position
		? `your ${position} largest-position limit`
		: "your unknown largest-position limit";
	return `The agent stops asking. It still cannot pass the hard risk rails: ${capPhrase}, ${dailyPhrase} and ${positionPhrase}. The kill switch stops it at once.`;
}

function settledReason<T>(result: PromiseSettledResult<T>): unknown {
	return result.status === "rejected" ? result.reason : null;
}

function noteFor(permission: AgentModeState | null): { text: string; tone: string } | null {
	if (!permission) return null;
	if (permission.mode === "ask") {
		return { text: "Ask: asks before every change. Reading every screen is free.", tone: "" };
	}
	if (permission.mode === "auto") {
		const limit = Number(permission.max_order_usd);
		const cap =
			permission.max_order_usd && Number.isFinite(limit) ? `, orders up to ${usd0(limit)}` : "";
		return {
			text: `Auto · smart: acts inside your limits${cap}. Asks for anything new, paid or above the cap.`,
			tone: " auto",
		};
	}
	if (permission.mode === "bypass") {
		return {
			text: "Bypass: never asks. The hard risk rails still hold, and the kill switch stops it.",
			tone: " bypass",
		};
	}
	return { text: "Read only: the agent cannot configure or trade.", tone: "" };
}

// The docked agent panel. The mode control reads and writes the API's permission
// mode: Ask and Auto are one immediate write, Bypass is a held confirmation with
// the PIN when one is set. The banner, the note and the selected button always
// come from the last server answer, never from what the click hoped would happen.
export function AgentPanel() {
	const [permission, setPermission] = useState<AgentModeState | null>(null);
	const [pinSet, setPinSet] = useState(false);
	const [readError, setReadError] = useState<string | null>(null);
	const [writeError, setWriteError] = useState<string | null>(null);
	const [pending, setPending] = useState(false);
	const [asking, setAsking] = useState(false);
	const [rails, setRails] = useState<RiskRails | null>(null);
	// A GET that was already in flight when a write succeeded must not paint the
	// old mode back over the server's new answer.
	const wrote = useRef(false);
	const mode = permission?.mode ?? null;
	const note = noteFor(permission);

	useEffect(() => {
		let live = true;
		Promise.allSettled([getPermissionMode(), getPinStatus()]).then(
			([modeResult, pinResult]) => {
				if (!live || wrote.current) return;
				const modeState = modeResult.status === "fulfilled" ? modeResult.value : null;
				const pinState = pinResult.status === "fulfilled" ? pinResult.value : null;
				if (modeState) setPermission(modeState);
				if (typeof modeState?.pin_set === "boolean") {
					setPinSet(modeState.pin_set);
				} else if (pinState) {
					setPinSet(pinState.set);
				}
				const failed = !modeState
					? settledReason(modeResult)
					: !pinState && typeof modeState.pin_set !== "boolean"
						? settledReason(pinResult)
						: null;
				if (failed) {
					const reason = agentReason(failed);
					setReadError(`${reason.code}: ${reason.message}`);
				}
			},
		);
		return () => {
			live = false;
		};
	}, []);

	function apply(state: AgentModeState) {
		setPermission(state);
		if (typeof state.pin_set === "boolean") setPinSet(state.pin_set);
	}

	// The Bypass dialog names the hard rails; they are read when it opens, and a
	// failed read is shown as unknown rather than filled with a guess.
	useEffect(() => {
		if (!asking) return;
		let live = true;
		void getRiskRails().then((next) => {
			if (live) setRails(next);
		});
		return () => {
			live = false;
		};
	}, [asking]);

	async function choose(next: "ask" | "auto") {
		if (pending) return;
		setPending(true);
		setWriteError(null);
		try {
			apply(await setPermissionMode(next));
			wrote.current = true;
		} catch (error) {
			const reason = agentReason(error);
			setWriteError(`${reason.code}: ${reason.message}`);
		} finally {
			setPending(false);
		}
	}

	return (
		<aside className="panel" data-testid="agent-panel" aria-label="Agent">
			<div className="hd">
				<Orb state="approval" size={36} label="Agent" />
				<div>
					<b>Agent</b>
					<span id="astate">Waiting for you · PAPER</span>
				</div>
				<span className="ses">
					<button type="button" className="btn ghost icon sm" aria-label="Past chats" disabled>
						<Icon name="time" size={16} />
					</button>
					<button type="button" className="btn ghost icon sm" aria-label="New chat" disabled>
						<Icon name="add" size={16} />
					</button>
					<button
						type="button"
						className="btn ghost icon sm"
						data-action="agent"
						aria-label="Close agent panel"
					>
						<Icon name="close" size={16} />
					</button>
				</span>
			</div>
			{mode === "bypass" && (
				<div className="bypassbar" role="alert" data-testid="bypass-banner">
					<Icon name="warning" size={16} />
					<span>{BYPASS_NOTE}</span>
					<button type="button" onClick={() => choose("ask")} disabled={pending}>
						Turn off
					</button>
				</div>
			)}
			<div className="body" id="thread" />
			<div className="foot">
				<div className="ctxs" id="ctxs" />
				<div className="composer">
					<Orb state="idle" size={20} />
					<input placeholder="Ask anything, or tell it what to set up" disabled aria-label="Ask the agent" />
					<button type="button" className="btn sm primary icon" aria-label="Send" disabled>
						<Icon name="send" size={16} />
					</button>
				</div>
				<div className="ptools">
					<div className="seg" id="amode" role="group" aria-label="Agent permission">
						{MODES.map((item) => (
							<button
								key={item.id}
								type="button"
								className={mode === item.id ? "on" : undefined}
								data-m={item.id}
								aria-pressed={mode === item.id}
								disabled={pending}
								onClick={() => (item.id === "bypass" ? setAsking(true) : choose(item.id))}
							>
								{item.label}
							</button>
						))}
					</div>
				</div>
				{note && <div className={`pnote${note.tone}`}>{note.text}</div>}
				{readError && (
					<div className="pnote" role="status">
						{readError}
					</div>
				)}
				{writeError && (
					<div className="note err mt-12" role="alert">
						{writeError}
					</div>
				)}
			</div>
			{asking && (
				<AgentPinDialog
					title="Turn on Bypass?"
					warn
					intro={<p>{bypassBody(rails, permission?.max_order_usd)}</p>}
					pinLabel="Enter your PIN"
					showPinLabel
					action="Hold to turn on Bypass"
					variant="sell"
					showPin={pinSet}
					onConfirm={async (pin) => {
						try {
							apply(await setPermissionMode("bypass", pin || undefined));
							wrote.current = true;
							setAsking(false);
							return null;
						} catch (error) {
							return agentReason(error);
						}
					}}
					onClose={() => setAsking(false)}
				/>
			)}
		</aside>
	);
}
