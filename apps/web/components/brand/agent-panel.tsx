// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useState } from "react";
import {
	getAgentModels,
	needsModelSetup,
	type AgentModelCatalog,
} from "@/lib/agent-api";
import { Icon } from "./icon";
import { Orb } from "./orb";

// Key setup is a server-side step: the provider key is stored through the
// provider-keys API and never entered in, or returned to, this app. The panel
// links to the instructions instead of offering a key field.
const KEY_SETUP_URL =
	"https://github.com/0xJ1nn/ezchain/blob/main/docs/PROVIDER-KEYS.md";

// Board's agent panel waiting state. The full docked agent conversation is #518;
// this keeps the shell honest without inventing a different design.
export function AgentPanel() {
	const [models, setModels] = useState<AgentModelCatalog | null>(null);

	useEffect(() => {
		let mounted = true;
		void getAgentModels().then((result) => {
			if (mounted && result.ok) setModels(result.data);
		});
		return () => {
			mounted = false;
		};
	}, []);

	const setup = needsModelSetup(models);

	return (
		<aside className="panel" data-testid="agent-panel" aria-label="Agent">
			<div className="hd">
				<Orb
					state={setup ? "unavailable" : "approval"}
					size={36}
					label={setup ? "Agent: model not set up" : "Agent"}
				/>
				<div>
					<b>Agent</b>
					<span id="astate">{setup ? "Set up your model · PAPER" : "Waiting for you · PAPER"}</span>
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
			<div className="body" id="thread">
				{setup && (
					<div className="note warn" role="status" data-testid="agent-model-setup">
						<strong>Set up your model.</strong> No model can answer yet: every provider
						either needs a key this workspace does not hold or is unavailable. Add the
						key on the server; it never enters this app.
						<div style={{ marginTop: 8 }}>
							<a
								className="btn sm primary"
								href={KEY_SETUP_URL}
								target="_blank"
								rel="noreferrer"
							>
								Key setup
							</a>
						</div>
					</div>
				)}
			</div>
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
