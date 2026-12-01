"use client";

import { useState } from "react";
import { HoldButton } from "@/components/ui-hold";
import { Icon } from "./icon";
import { Orb } from "./orb";

type Mode = "ask" | "auto" | "bypass";

// The panel chrome follows the board's agent shell. The conversation runtime is not
// exposed to the browser in this build, so the body stays empty rather than showing
// a different design.
export function AgentPanel() {
	const [mode, setMode] = useState<Mode>("ask");
	const [bypassArmed, setBypassArmed] = useState(false);

	function select(next: Mode) {
		if (next === "bypass") return;
		setMode(next);
	}

	return (
		<aside className="panel" data-testid="agent-panel" aria-label="Agent">
			<div className="hd">
				<Orb state={mode === "bypass" ? "approval" : "idle"} size={36} />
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
					<button type="button" className="btn ghost icon sm" aria-label="Close agent" data-action="agent">
						<Icon name="close" size={16} />
					</button>
				</span>
			</div>
			{mode === "bypass" && (
				<div className="bypassbar" role="alert">
					<Icon name="warning" size={16} />
					<span>Bypass is on. The agent acts without asking, inside the hard risk rails.</span>
					<button type="button" onClick={() => setMode("ask")}>Turn off</button>
				</div>
			)}
			<div className="body" />
			<div className="foot">
				<div className="composer">
					<Orb state="idle" size={20} />
					<input placeholder="Ask anything, or tell it what to set up" aria-label="Ask the agent" disabled />
					<button className="btn sm primary icon" aria-label="Send" disabled>
						<Icon name="send" size={16} />
					</button>
				</div>
				<div className="ptools">
					<div className="seg" id="amode">
						<button type="button" data-m="ask" className={mode === "ask" ? "on" : ""} aria-pressed={mode === "ask"} onClick={() => select("ask")}>
							Ask
						</button>
						<button type="button" data-m="auto" className={mode === "auto" ? "on" : ""} aria-pressed={mode === "auto"} onClick={() => select("auto")}>
							Auto · smart
						</button>
						<button type="button" data-m="bypass" className={mode === "bypass" ? "on" : ""} aria-pressed={mode === "bypass"} onClick={() => setBypassArmed(true)}>
							Bypass
						</button>
					</div>
					{bypassArmed && mode !== "bypass" ? (
						<HoldButton variant="danger" size="sm" onConfirm={() => { setMode("bypass"); setBypassArmed(false); }}>
							Hold for Bypass
						</HoldButton>
					) : (
						<button type="button" className="btn sm ghost model" disabled>
							hy4 Flash<span className="badge green">Free</span>
							<Icon name="chevron-down" size={14} />
						</button>
					)}
				</div>
				<div className={`pnote${mode === "bypass" ? " bypass" : mode === "auto" ? " auto" : ""}`}>
					{mode === "bypass"
						? "Bypass is on. The agent acts without asking, inside the hard risk rails."
						: mode === "auto"
							? "Auto · smart runs routine work; anything risky comes back for approval."
							: "Ask only suggests; nothing runs without approval."}
				</div>
			</div>
		</aside>
	);
}
