// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { Badge, Panel } from "@/components/ui";
import { Icon } from "@/components/brand/icon";

// Structural match for wireframe 01. No credential field is active: this build
// has no browser sign-in endpoint and must never collect a secret or key.
export default function SignInPage() {
	return (
		<AppShell active="settings">
			<header className="ph">
				<h1>Sign in</h1>
				<div className="ctl">
					<Badge tone="ghost">Local instance</Badge>
					<Link className="btn sm" href="/onboarding">First run</Link>
				</div>
			</header>
			<div className="split">
				<Panel title="Authentication" sub="passkey first, then fallback">
					<div className="stack-sm">
						<button type="button" className="btn primary lg block" disabled title="No browser sign-in endpoint in this build">
							Continue with passkey
						</button>
						<p className="small muted">Touch ID / Windows Hello · hardware-bound · nothing leaves the device.</p>
						<div className="seg" role="group" aria-label="Fallback method">
							<button type="button" className="on" disabled>Authenticator code</button>
							<button type="button" disabled>Password</button>
							<button type="button" disabled>Recovery code</button>
						</div>
						<label className="field">
							<span>6-digit code from your authenticator</span>
							<input className="input mono" disabled aria-label="Authenticator code" placeholder="—" />
						</label>
						<button type="button" className="btn lg" disabled>Verify code</button>
						<p className="note">
							Sign-in and vault unlock are operator-surface flows in this build. The browser collects
							no password, code, recovery phrase or key, and no credential is sent anywhere.
						</p>
					</div>
				</Panel>
				<Panel title="Security facts" sub="before you type anything">
					<ul className="list">
						<li className="row"><Icon name="lock-closed" size={16} /><span>Keys never reach the web app. Signing happens in the executor.</span></li>
						<li className="row"><Icon name="shield-checkmark" size={16} /><span>Paper mode never broadcasts to a venue.</span></li>
						<li className="row"><Icon name="warning" size={16} /><span>Read the risk notice before trading.</span></li>
					</ul>
					<Link className="btn mt-12" href="/">Return to the workstation</Link>
				</Panel>
			</div>
		</AppShell>
	);
}
