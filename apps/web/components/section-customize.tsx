// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The board's Customize control (.custom/.pop/.cbx): one popover of field checkboxes
// and a reset, stored per section. `useSectionFields` is the owner's state; the popover
// is rendered next to it so a table and its control always read the same set.

import { useEffect, useRef, useState } from "react";

import { Icon } from "@/components/brand/icon";
import {
	readSectionFields,
	resetSectionFields,
	sectionDefaults,
	sectionSpec,
	writeSectionFields,
	type SectionId,
} from "@/lib/section-fields";

export interface SectionFieldState {
	fields: Set<string>;
	/** False until the browser store has been read; the first paint uses the defaults. */
	ready: boolean;
	toggle: (key: string) => void;
	reset: () => void;
}

export function useSectionFields(section: SectionId): SectionFieldState {
	const [fields, setFields] = useState<Set<string>>(() => sectionDefaults(section));
	const [ready, setReady] = useState(false);

	useEffect(() => {
		setFields(readSectionFields(section));
		setReady(true);
	}, [section]);

	const toggle = (key: string) => {
		setFields((current) => {
			const next = new Set(current);
			if (next.has(key)) next.delete(key);
			else next.add(key);
			writeSectionFields(section, next);
			return next;
		});
	};

	const reset = () => {
		resetSectionFields(section);
		setFields(sectionDefaults(section));
	};

	return { fields, ready, toggle, reset };
}

export function SectionCustomize({
	section,
	fields,
	onToggle,
	onReset,
}: {
	section: SectionId;
	fields: Set<string>;
	onToggle: (key: string) => void;
	onReset: () => void;
}) {
	const [open, setOpen] = useState(false);
	const custom = useRef<HTMLDivElement>(null);
	const spec = sectionSpec(section);

	useEffect(() => {
		if (!open) return;
		const close = (event: MouseEvent) => {
			if (!custom.current?.contains(event.target as Node)) setOpen(false);
		};
		const escape = (event: KeyboardEvent) => {
			if (event.key === "Escape") setOpen(false);
		};
		document.addEventListener("click", close);
		document.addEventListener("keydown", escape);
		return () => {
			document.removeEventListener("click", close);
			document.removeEventListener("keydown", escape);
		};
	}, [open]);

	return (
		<div className="custom" ref={custom}>
			<button
				type="button"
				className="btn sm ghost"
				aria-haspopup="true"
				aria-expanded={open}
				onClick={(event) => {
					event.stopPropagation();
					setOpen((value) => !value);
				}}
			>
				<Icon name="options" size={16} />
				Customize
			</button>
			{open ? (
				<div className="pop on" role="menu" aria-label={`${spec.name} fields`}>
					<div className="ph2">
						<span>{spec.name}</span>
						<button type="button" onClick={onReset}>
							Reset
						</button>
					</div>
					{spec.fields.map((field) => (
						<label key={field.key}>
							<input
								type="checkbox"
								className="cbx"
								checked={fields.has(field.key)}
								onChange={() => onToggle(field.key)}
							/>
							{field.label}
						</label>
					))}
				</div>
			) : null}
		</div>
	);
}
