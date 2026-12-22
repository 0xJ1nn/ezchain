// SPDX-License-Identifier: AGPL-3.0-or-later
import { notFound } from "next/navigation";
import { AppShell } from "@/components/shell";
import { ApprovalCard } from "@/components/agent/approval-card";
import { APPROVAL_STATES } from "@ezchain/ui";
import { FixtureBadge } from "@/components/ops";
import { MarketSpark, PositionTile } from "@ezchain/ui";
import { positionTiles } from "@/lib/position-fixtures";
import {
	Badge,
	ButtonLink,
	LiveDot,
	Meter,
	Panel,
	Stat,
	TokenAvatar,
} from "@/components/ui";
import { referenceSurfacesEnabled } from "@/lib/runtime";
import { TradeChartDemo } from "./trade-chart-demo";
import {
	ORB_FRAME,
	Orb,
	orbStateForPanel,
	type OrbState,
	type PanelState,
} from "@ezchain/ui";

const ORB_STATES: OrbState[] = [
	"idle",
	"listening",
	"speaking",
	"thinking",
	"working",
	"approval",
	"done",
	"stopped",
	"killed",
	"error",
	"budget",
	"unavailable",
	"streaming",
	"blocked",
];

// The board's stand-in voice signal (design/brand/orb.js ezOrbVoice), sampled
// once so the gallery's listening and speaking bars draw at the board's varied
// levels instead of resting flat. In the panel the caller passes the real
// mic or speech level through Orb's voice prop.
function voiceLevels(speaking: boolean): number[] {
	const t = 1.2;
	const env = speaking
		? 0.55 + 0.45 * Math.abs(Math.sin(t * 0.9))
		: 0.35 + 0.3 * Math.abs(Math.sin(t * 0.5));
	return Array.from({ length: 72 }, (_, i) => {
		const v =
			env *
			(0.25 +
				0.75 *
					Math.abs(Math.sin(i * 0.55 + t * (speaking ? 2.2 : 1.4)) * Math.cos(i * 0.21 - t)));
		return Math.max(0.15, v * 2.4);
	});
}

const PANEL_STATES: PanelState[] = [
	"idle",
	"streaming",
	"approval",
	"error",
	"budget",
	"unavailable",
	"blocked",
];

const APPROVAL_FACTS = [
	{ label: "Order", value: "Market" },
	{ label: "Stop", value: "−6% · $3,301.45" },
	{ label: "Quote", value: "Coinbase · 1 s" },
	{ label: "Worst case", value: "−$30.00", tone: "down" as const },
	{ label: "Book after", value: "4.8% ETH" },
	{ label: "Budget left", value: "$1,500" },
];

const APPROVAL_HEADLINE = {
	symbol: "ETH",
	color: "#8c93f5",
	side: "Buy",
	amount: "$500.00",
	quote: "≈ 0.1424 ETH at $3,512.18",
	mode: "PAPER",
};

const AGENT_WORDS =
	"Cleanest trend of the majors this week, deep volume, and a small slice of the book.";

export default function ComponentsPage() {
	// Design documentation: reachable in the development (fixture) build only.
	if (!referenceSurfacesEnabled()) notFound();

	const approvalExpiry = new Date(Date.now() + 28_000).toISOString();

	return (
		<AppShell active="components">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">Reference / Components</div>
					<h1>Components</h1>
					<p className="sub">
						The primitives the operator UI actually uses. Sample values are fixture strings
						from the shared view models; the gallery shows real components, not screenshots.
					</p>
				</div>
				<div className="page-actions">
					<FixtureBadge />
					<a className="btn" href="https://github.com/0xJ1nn/ezchain/blob/main/design/wireframe/29-components.html" rel="noreferrer">
						Wireframe
					</a>
				</div>
			</header>

			<div className="split">
				<div className="stack">
					<Panel title="Agent approval" sub="eight states, server facts apart from the agent's words">
						<div className="grid cols-2" data-testid="approval-gallery">
							{APPROVAL_STATES.map((state) => (
								<ApprovalCard
									key={state}
									// The pending card is the interactive demo: it keeps its own
									// state so the hold can show the transition. The other seven
									// are the server's declared states, rendered as they are.
									state={state === "pending" ? undefined : state}
									testId={state === "pending" ? "approval-card" : `approval-card-${state}`}
									headline={APPROVAL_HEADLINE}
									facts={APPROVAL_FACTS}
									reasons={
										state === "risk-blocked"
											? [
													{
														code: "SAFETY_UNVERIFIED",
														message: "Token safety is not verified.",
													},
												]
											: [
													{ code: "SIZE_OK", message: "Under the 5% single-asset limit." },
													{
														code: "NEEDS_APPROVAL",
														message: "Agent orders above $250 need you.",
													},
												]
									}
									warnings={
										state === "pending"
											? []
											: [
													{
														code: "POSITION_LIMIT",
														message: "Position size would exceed the configured limit.",
													},
												]
									}
									expiresAt={state === "pending" ? approvalExpiry : null}
									agentWords={AGENT_WORDS}
									note={
										state === "rejected"
											? "The person said the stop was wrong."
											: state === "failed"
												? "VENUE_UNREACHABLE: the venue did not answer."
												: null
									}
								/>
							))}
						</div>
						<p className="note mt-12">
							The facts, the reason codes and the expiry come from the server; the agent&apos;s
							words keep their own dashed box. A person passes the amber warning rows with the
							same 650 ms hold as the ticket; a refusal (risk-blocked) has no hold. The pending
							card here changes only its own state and sends no order.
						</p>
					</Panel>

					<Panel title="Agent orb" sub="board frames, both skins, panel-driven">
						<div className="row" data-testid="orb-gallery" style={{ flexWrap: "wrap", gap: 18 }}>
							{ORB_STATES.map((state) => (
								<figure
									key={state}
									data-orb={state}
									style={{ margin: 0, display: "grid", justifyItems: "center", gap: 6 }}
								>
									<Orb
										state={state}
										size={72}
										voice={
											state === "listening"
												? voiceLevels(false)
												: state === "speaking" || state === "streaming"
													? voiceLevels(true)
													: undefined
										}
									/>
									<figcaption className="micro">
										{state} · {ORB_FRAME[state]}
									</figcaption>
								</figure>
							))}
						</div>
						<div className="row mt-12" data-testid="panel-orb-gallery" style={{ flexWrap: "wrap", gap: 8 }}>
							{PANEL_STATES.map((panel) => (
								<span className="tag" key={panel} data-panel={panel}>
									{panel} → {orbStateForPanel(panel)}
								</span>
							))}
						</div>
						<p className="note mt-12">
							The twelve drawn states are the board&apos;s. The panel names{" "}
							<code className="mono">streaming</code> and <code className="mono">blocked</code>, which
							the board did not draw: they reuse the speaking and kill-switch frames rather than
							invent a thirteenth. Theme and reduced motion are the shell&apos;s, not the orb&apos;s.
						</p>
					</Panel>

					<Panel title="Badges" sub="tone vocabulary">
						<div className="row">
							<Badge>default</Badge>
							<Badge tone="ok">ok</Badge>
							<Badge tone="warn">warn</Badge>
							<Badge tone="err">err</Badge>
							<Badge tone="info">info</Badge>
							<span className="badge solid">solid</span>
							<Badge tone="ghost">ghost</Badge>
							<Badge tone="info">info</Badge>
							<Badge tone="ghost">FIXTURE</Badge>
							<Badge tone="ghost">PAPER</Badge>
						</div>
						<p className="note mt-12">
							Tone is semantic: <span className="mono">err</span> means a hard failure or a
							negative money value, not decoration. Fixture and paper labels are always
							visible in context.
						</p>
					</Panel>

					<Panel title="Stats" sub="KPI primitive" flush>
						<div className="kpi-band">
							<Stat label="Hero" value="$9,870.80" meta="paper equity" hero />
							<Stat label="Signed" value="−$129.20" tone="err" meta="unrealized" />
							<Stat label="Count" value="4" meta="open positions" />
						</div>
					</Panel>

					<Panel title="Meters" sub="bounded visual only">
						<div className="stack-sm">
							<div className="between small">
								<span>Normal</span>
								<span className="mono">60%</span>
							</div>
							<Meter width="60%" label="Normal usage" valueText="60 percent" />
							<div className="between small">
								<span>Warning</span>
								<span className="mono">82%</span>
							</div>
							<Meter
								width="82%"
								tone="warn"
								label="Warning usage"
								valueText="82 percent"
							/>
							<div className="between small">
								<span>Error</span>
								<span className="mono">97%</span>
							</div>
							<Meter width="97%" tone="err" label="Error usage" valueText="97 percent" />
						</div>
						<p className="note mt-12">
							Meters display a supplied width. They are not fed by a live limit read model;
							the risk page says so rather than inventing a cap.
						</p>
					</Panel>

					<Panel title="Tables" sub="dense data display" flush>
						<div className="table-wrap">
							<table className="table compact">
								<thead>
									<tr>
										<th>Token</th>
										<th>State</th>
										<th className="num">Value</th>
										<th>Source</th>
									</tr>
								</thead>
								<tbody>
									<tr>
										<td>
											<span className="row">
												<TokenAvatar size="sm">BO</TokenAvatar>
												<span>BONK</span>
											</span>
										</td>
										<td>
											<Badge tone="ok">riding</Badge>
										</td>
										<td className="num">$62.84</td>
										<td className="small">
											<LiveDot /> jupiter · 2s
										</td>
									</tr>
									<tr>
										<td>
											<span className="row">
												<TokenAvatar size="sm">MO</TokenAvatar>
												<span>MOCHI</span>
											</span>
										</td>
										<td>
											<Badge tone="warn">unknown mark</Badge>
										</td>
										<td className="num">—</td>
										<td className="small">
											<LiveDot tone="dead" /> no source
										</td>
									</tr>
								</tbody>
							</table>
						</div>
					</Panel>
				</div>

				<div className="stack">
					<Panel title="Tokens & live dots" sub="identity and freshness">
						<div className="row">
							<TokenAvatar>BK</TokenAvatar>
							<TokenAvatar size="sm">AE</TokenAvatar>
							<span className="chain">
								<span className="sq">S</span> Solana
							</span>
						</div>
						<div className="hr" />
						<div className="stack-sm small">
							<div>
								<LiveDot /> fresh mark
							</div>
							<div>
								<LiveDot tone="stale" /> stale mark
							</div>
							<div>
								<LiveDot tone="dead" /> unknown or dead source
							</div>
						</div>
						<p className="note mt-12">
							A dot is always paired with a source name and an age. The dot alone is never the
							only evidence of freshness.
						</p>
					</Panel>

					<Panel title="Buttons and links" sub="all targets are real routes">
						<div className="row">
							<ButtonLink href="/markets" variant="primary">
								Primary
							</ButtonLink>
							<ButtonLink href="/markets">Default</ButtonLink>
							<ButtonLink href="/markets" variant="ghost">
								Ghost
							</ButtonLink>
							<ButtonLink href="/risk" variant="danger">
								Danger
							</ButtonLink>
						</div>
						<div className="row mt-12">
							<ButtonLink href="/positions" size="sm">
								Small
							</ButtonLink>
							<ButtonLink href="/positions" block>
								Block link
							</ButtonLink>
						</div>
						<p className="note mt-12">
							There is no standalone button primitive on purpose: navigation is a link. A
							tile action that cannot run keeps its label and stays in the tab order with
							aria-disabled, so a keyboard user can hear why it does nothing.
						</p>
					</Panel>

					<Panel title="Chart frame" sub="fixture sparkline">
						<div className="between">
							<span className="mono">BONK · 7d</span>
							<span className="row" style={{ gap: 8 }}>
								<MarketSpark
									values={[8, 9, 8.4, 10.2, 11, 10.4, 12]}
									label="Sample upward sparkline"
								/>
								<Badge tone="ghost">FIXTURE</Badge>
							</span>
						</div>
						<div className="hr" />
						<div className="between">
							<span className="mono">AERO · 7d</span>
							<span className="row" style={{ gap: 8 }}>
								<MarketSpark
									values={[12, 11.2, 11.8, 10.4, 10.8, 9.9, 9.4]}
									tone="err"
									label="Sample downward sparkline"
								/>
								<Badge tone="ghost">FIXTURE</Badge>
							</span>
						</div>
						<p className="note mt-12">
							The series is a display fixture. Market charts on real pages come from the API
							and carry their source and freshness.
						</p>
					</Panel>

					<Panel
						title="Position tile"
						sub="the signature component"
						action={<FixtureBadge />}
						footer="One sample from the shared PositionTileView fixture. All eleven states are on the state gallery; none of the actions execute here."
					>
						<div className="grid cols-2 tiles">
							<PositionTile position={positionTiles[0]} />
						</div>
					</Panel>

					<Panel
						title="Trade chart"
						sub="second renderer of the shared chart"
						action={<FixtureBadge />}
						footer="The trade screen's chart, imported here from the shared package with fixture bars and no exit lines. Its text summary and table alternative follow the drawing."
					>
						<TradeChartDemo />
					</Panel>

					<Panel title="Overlays" sub="documented, not activated">
						<div className="drawer-demo" data-testid="gallery-drawer">
							<div className="panel-head"><h3>Drawer</h3></div>
							<div className="small muted">
								A side surface. The builder&apos;s dry-run and backtest panels use this shape; they are
								static here so the gallery never mutates state.
							</div>
						</div>
						<div className="modal-demo mt-12" data-testid="gallery-modal">
							<div className="panel-head"><h3>Confirmation</h3></div>
							<div className="small muted">
								Destructive actions arm in place elsewhere. A modal is shown here only as a documented
								shape, with no action attached.
							</div>
						</div>
						<div className="toast-demo mt-12" data-testid="gallery-toast">
							<span className="badge ok">DONE</span>
							<span className="small">A result notice carries its reason; it is never a fabricated fill.</span>
						</div>
					</Panel>

					<Panel title="Notes and annotations" sub="explanatory primitives">
						<div className="note">A plain note for supporting context.</div>
						<div className="note warn mt-12">A warning note for a live risk or stale input.</div>
						<div className="note err mt-12">An error note with the API reason.</div>
						<div className="annotation mt-12">
							<b>Annotation</b> — dashed, used for wireframe rationale. Press{" "}
							<kbd>k</kbd> to reach the kill switch from anywhere.
						</div>
					</Panel>
				</div>
			</div>

			<Panel title="Spacing and type" sub="existing tokens" className="mt-16">
				<div className="grid cols-3">
					<div>
						<div className="micro">Micro label</div>
						<div className="small">Small supporting text</div>
						<div>Body text</div>
						<div className="strong">Strong body text</div>
					</div>
					<div>
						<div className="mono">mono · 0.00003142</div>
						<div className="mono">mono · 2026-10-22T09:41:08Z</div>
						<div className="muted">muted · unknown is —</div>
					</div>
					<div>
						<div className="row">
							<span className="badge ghost">chip</span>
							<span className="tag">tag</span>
							<span className="pill badge">pill</span>
						</div>
						<div className="micro mt-8">No new visual language was introduced for this slice.</div>
					</div>
				</div>
			</Panel>
		</AppShell>
	);
}
