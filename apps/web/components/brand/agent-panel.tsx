// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useState } from "react";
import { HoldButton } from "@/components/ui-hold";
import { Icon } from "./icon";
import { Orb, type OrbState } from "./orb";

type Mode = "ask" | "auto" | "bypass";

// The panel's controls and semantics are the board's. The runtime itself is not
// exposed to the browser in this build: there is no session stream or scoped
// browser key. The composer says so instead of pretending to send a message.
export function AgentPanel() {
	const [mode, setMode] = useState<Mode>("ask");
	const [bypassArmed, setBypassArmed] = useState(false);

	function select(next: Mode) {
		if (next === "bypass") return;
		setMode(next);
	}

	const state: OrbState = mode === "bypass" ? "approval" : "unavailable";

	return (
		<aside className="panel" data-testid="agent-panel" aria-label="Agent panel">
			<header className="hd">
				<Orb state={state} size={36} />
				<b>The Core</b>
				<span className="spacer" />
				<button type="button" className="btn sm" disabled title="No browser session is available">
					Past chats
				</button>
				<button type="button" className="btn sm" disabled title="No browser session is available">
					New chat
				</button>
				<button type="button" className="btn sm" data-action="agent" aria-label="Close agent panel">
					<Icon name="close" size={16} />
				</button>
			</header>

			{mode === "bypass" && (
				<div role="alert" className="bypassbar">
					<Icon name="warning" size={16} />
					<span>Bypass is selected. Actions still need a held approval; the kill switch stops every path.</span>
				</div>
			)}

			<div className="body">
				<p className="msg-agent">
					<span className="who">The Core</span>
					Agent sessions and streaming are not exposed to the browser in this build. Approvals stay
					in the operator surface. No key, signing capability or provider credential is sent here.
				</p>
				<div className="tool" aria-label="Runtime boundary">
					<Icon name="lock-closed" size={14} />
					<b>Operator boundary</b>
					<span className="m">read only</span>
				</div>
			</div>

			<footer className="foot">
				<div className="ctxs" aria-label="Screen context">
					<span className="fact">Paper mode</span>
					<span className="fact">No wallet key</span>
				</div>
				<div className="composer">
					<Orb state="idle" size={20} />
					<input
						type="text"
						disabled
						aria-label="Ask the agent"
						placeholder="Ask anything, or tell it what to set up"
					/>
					<button type="button" className="btn sm" disabled aria-label="Send message">
						<Icon name="send" size={16} />
					</button>
				</div>
				<div className="ptools" role="group" aria-label="Agent mode">
					<div className="seg" id="amode">
						<button type="button" data-m="ask" className={mode === "ask" ? "on" : ""} aria-pressed={mode === "ask"} onClick={() => select("ask")}>
							Ask
						</button>
						<button type="button" data-m="auto" className={mode === "auto" ? "on" : ""} aria-pressed={mode === "auto"} onClick={() => select("auto")}>
							Auto · smart
						</button>
						<button
							type="button"
							data-m="bypass"
							className={mode === "bypass" ? "on" : ""}
							aria-pressed={mode === "bypass"}
							onClick={() => setBypassArmed(true)}
						>
							Bypass
						</button>
					</div>
					{bypassArmed && mode !== "bypass" && (
						<HoldButton variant="danger" size="sm" onConfirm={() => { setMode("bypass"); setBypassArmed(false); }}>
							Hold for Bypass
						</HoldButton>
					)}
					{mode !== "bypass" ? (
						<span className="pnote">
							{mode === "auto" ? "Auto proposes actions; smart checks still apply." : "Ask only suggests; nothing runs without approval."}
						</span>
					) : (
						<HoldButton variant="danger" size="sm" onConfirm={() => setMode("ask")}>
							Exit Bypass
						</HoldButton>
					)}
				</div>
			</footer>
		</aside>
	);
}
