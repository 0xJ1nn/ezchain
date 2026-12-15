// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import type { ReactNode } from "react";
import { Badge, LiveDot } from "@ezchain/ui";

// The shared package owns the primitives every renderer needs. Re-exported here
// so the application keeps one import path for its own components.
export { Badge, LiveDot };

export { LiquidPills } from "./ui-hold";
export type { ButtonVariant, ButtonSize } from "./ui-hold";
export { Coin, chainIcon } from "./coin";
export type { CoinSize } from "./coin";
export { AssetLabel } from "./asset-label";
import type { ButtonVariant, ButtonSize } from "./ui-hold";

function cx(...parts: Array<string | false | null | undefined>) {
	return parts.filter(Boolean).join(" ");
}

export function Panel({
	title,
	sub,
	action,
	children,
	flush = false,
	className,
	footer,
}: {
	title?: ReactNode;
	sub?: ReactNode;
	action?: ReactNode;
	children: ReactNode;
	flush?: boolean;
	className?: string;
	footer?: ReactNode;
}) {
	return (
		<section className={cx("panel", className)}>
			{(title || action) && (
				<div className="panel-head">
					{title && <h2>{title}</h2>}
					{sub && <span className="sub">{sub}</span>}
					{action && <div className="right">{action}</div>}
				</div>
			)}
			<div className={cx("panel-body", flush && "flush")}>{children}</div>
			{footer && <div className="panel-foot">{footer}</div>}
		</section>
	);
}

export function Stat({
	label,
	value,
	meta,
	hero = false,
	tone,
	title,
}: {
	label: ReactNode;
	value: ReactNode;
	meta?: ReactNode;
	hero?: boolean;
	tone?: "ok" | "err" | "warn";
	title?: string;
}) {
	return (
		<div className={cx("stat", hero && "hero-stat")}>
			<div className="label">{label}</div>
			<div className={cx("value", !hero && "sm", tone)} title={title}>
				{value}
			</div>
			{meta && <div className="meta">{meta}</div>}
		</div>
	);
}

export function Meter({
	width,
	tone,
	label,
	valueText,
}: {
	width: string;
	tone?: "ok" | "warn" | "err";
	label: string;
	valueText: string;
}) {
	return (
		<div
			className="meter"
			role="progressbar"
			aria-label={label}
			aria-valuetext={valueText}
			aria-valuemin={0}
			aria-valuemax={100}
			aria-valuenow={Number.parseInt(width, 10)}
		>
			<div className={cx("fill", tone)} style={{ width }} />
		</div>
	);
}

export function TokenAvatar({
	children,
	size,
}: {
	children: ReactNode;
	size?: "sm";
}) {
	return <span className={cx("token", size === "sm" && "sm")}>{children}</span>;
}

export function ButtonLink({
	href,
	children,
	variant = "default",
	size,
	block = false,
}: {
	href: string;
	children: ReactNode;
	variant?: ButtonVariant;
	size?: ButtonSize;
	block?: boolean;
}) {
	return (
		<Link
			className={cx(
				"btn",
				variant !== "default" && variant,
				size !== "md" && size,
				block && "block",
			)}
			href={href}
		>
			{children}
		</Link>
	);
}
