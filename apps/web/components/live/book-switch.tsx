// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import type { Book } from "@/lib/live-book";

/** Two separate accounts, one on screen at a time. They are never added together. */
export function BookSwitch({ path, book }: { path: string; book: Book }) {
	return (
		<nav className="seg" aria-label="Account book" data-testid="book-switch">
			<Link href={path} className={book === "paper" ? "on" : undefined} aria-current={book === "paper" ? "page" : undefined}>
				Paper
			</Link>
			<Link href={`${path}?book=live`} className={book === "live" ? "on" : undefined} aria-current={book === "live" ? "page" : undefined}>
				Live
			</Link>
		</nav>
	);
}
