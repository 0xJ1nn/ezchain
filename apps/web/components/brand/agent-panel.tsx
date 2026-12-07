// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import { Icon } from "./icon";
import { Orb } from "./orb";

// Board's agent panel waiting state. The full docked agent conversation is #518;
// this keeps the shell honest without inventing a different design.
export function AgentPanel() {
	return (
		<aside className="panel" data-testid="agent-panel" aria-label="Agent">
			<div className="hd">
				<Orb state="approval" size={36} label="Agent" />
				<div>
					<b>Agent</b>
					<span id="astate">Waiting for you · PAPER</span>
				</div>
				<span className="ses">
					<Link className="btn ghost icon sm" href="/agent" aria-label="Agent page">
						<Icon name="time" size={16} />
					</Link>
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
					<div className="seg" id="amode">
						<button type="button" className="on" data-m="ask">
							Ask
						</button>
						<button type="button" data-m="auto">
							Auto · smart
						</button>
						<button type="button" data-m="bypass">
							Bypass
						</button>
					</div>
				</div>
				<div className="pnote" id="pnote" />
			</div>
		</aside>
	);
}
