// SPDX-License-Identifier: AGPL-3.0-or-later
// Everything on the page except the film and the order path: tabs, the sample ledger, the sample
// approval, and the parts that move as you scroll.
(() => {
	const $ = (id) => document.getElementById(id);
	const root = document.documentElement;
	const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
	root.classList.add("js");

	// Tabs: product screens and install commands.
	for (const list of document.querySelectorAll("[role=tablist]")) {
		const tabs = [...list.querySelectorAll("[role=tab]")];
		const pick = (tab, focus) => {
			for (const t of tabs) {
				const on = t === tab;
				t.setAttribute("aria-selected", String(on));
				t.tabIndex = on ? 0 : -1;
				$(t.getAttribute("aria-controls")).hidden = !on;
			}
			if (focus) tab.focus();
		};
		tabs.forEach((t, i) => {
			t.addEventListener("click", () => pick(t));
			t.addEventListener("keydown", (e) => {
				const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
				if (!step) return;
				e.preventDefault();
				pick(tabs[(i + step + tabs.length) % tabs.length], true);
			});
		});
	}

	for (const b of document.querySelectorAll("[data-copy]"))
		b.addEventListener("click", async () => {
			try {
				await navigator.clipboard.writeText($(b.dataset.copy).textContent.trim());
				b.textContent = "Copied";
			} catch {
				b.textContent = "Select and copy";
			}
			setTimeout(() => (b.textContent = "Copy"), 1600);
		});

	// The sample ledger. Every amount is whole cents, so each order adds up to exactly zero.
	const PRICE = 12500;
	const FEE_BPS = 30;
	const HOLD = 650;
	const rows = $("rows");
	const total = { cash: 1000000, held: 0, fees: 0 };
	let order = 0;
	const usd = (c, sign) => {
		const s = (Math.abs(c) / 100).toLocaleString("en-US", { minimumFractionDigits: 2 });
		return (c < 0 ? "−" : sign && c > 0 ? "+" : "") + "$" + s;
	};
	const paint = () => {
		$("cash").textContent = usd(total.cash);
		$("held").textContent = usd(total.held);
		$("fees").textContent = usd(total.fees);
		$("units").textContent = (total.held / PRICE).toFixed(4) + " SOL";
		$("sum").textContent = usd(total.cash + total.held + total.fees - 1000000);
		$("sell").disabled = total.held === 0;
	};
	const write = (side, legs) => {
		order += 1;
		for (const [account, cents] of legs) {
			const tr = document.createElement("tr");
			if (order > 1) tr.className = "new";
			for (const [text, cls] of [
				[`#${order} ${side}`, side],
				[account, ""],
				[usd(cents, true), cents < 0 ? "neg" : "pos"],
			]) {
				const td = document.createElement("td");
				td.textContent = text;
				if (cls) td.className = cls;
				tr.append(td);
			}
			rows.prepend(tr);
		}
		while (rows.children.length > 6) rows.lastElementChild.remove();
		paint();
		if (order > 1) show(legs);
	};
	// The three amounts fly into the total, and the total lands on zero again
	const fly = $("fly");
	const show = (legs) => {
		if (still) return;
		fly.replaceChildren();
		for (const [, cents] of legs) {
			const s = document.createElement("span");
			s.className = cents < 0 ? "neg" : "pos";
			s.textContent = usd(cents, true);
			fly.append(s);
		}
		const sum = $("sum");
		const from = performance.now() + 420;
		const parts = legs.map(([, c]) => c);
		const land = (now) => {
			const t = (now - from) / 720;
			if (t >= 1) {
				paint();
				sum.classList.remove("hit");
				void sum.offsetWidth;
				sum.classList.add("hit");
				return;
			}
			// The running total after one row, then two, then all three
			const seen = t < 0 ? 0 : 1 + Math.floor(t * 2);
			sum.textContent = usd(parts.slice(0, seen).reduce((a, b) => a + b, 0));
			requestAnimationFrame(land);
		};
		requestAnimationFrame(land);
	};
	const fee = (c) => Math.round((c * FEE_BPS) / 10000);
	const buy = () => {
		const spend = Math.min(Number($("size").value) * 100, total.cash);
		if (!spend) return say("The sample cash is used up. Sell to free some.");
		const f = fee(spend);
		total.cash -= spend;
		total.held += spend - f;
		total.fees += f;
		write("buy", [["fees", f], ["position", spend - f], ["cash", -spend]]);
		say(`Bought ${usd(spend)} on paper. Three rows, sum zero.`);
	};
	const sell = () => {
		const out = total.held;
		const f = fee(out);
		total.held = 0;
		total.cash += out - f;
		total.fees += f;
		write("sell", [["fees", f], ["cash", out - f], ["position", -out]]);
		say(`Sold ${usd(out)} on paper. Three rows, sum zero.`);
	};
	const say = (t) => ($("said").textContent = t);
	const size = $("size");
	const label = () => ($("size-out").textContent = "$" + size.value);
	size.addEventListener("input", label);

	// Hold to confirm, 650 ms, as in the app. Letting go early cancels.
	const asked = (yes) => {
		$("ask").classList.add(yes ? "yes" : "no");
		$("asked").textContent = yes ? "Approved by you. The order now passes the same six gates." : "Rejected by you. Nothing was placed.";
		$("approve").disabled = $("reject").disabled = true;
		setTimeout(() => {
			$("ask").classList.remove("yes", "no");
			$("asked").textContent = "Nothing happens until you decide.";
			$("approve").disabled = $("reject").disabled = false;
		}, 4200);
	};
	$("reject").addEventListener("click", () => asked(false));
	for (const [id, act] of [["buy", buy], ["sell", sell], ["approve", () => asked(true)]]) {
		const b = $(id);
		let timer = 0;
		const stop = () => {
			clearTimeout(timer);
			timer = 0;
			b.classList.remove("held");
		};
		const begin = () => {
			if (timer || b.disabled) return;
			b.classList.add("held");
			timer = setTimeout(() => {
				stop();
				act();
			}, HOLD);
		};
		const early = () => {
			if (!timer) return;
			stop();
			(id === "approve" ? (t) => ($("asked").textContent = t) : say)("Released early, so nothing was sent.");
		};
		b.addEventListener("pointerdown", (e) => e.button === 0 && begin());
		b.addEventListener("pointerup", early);
		b.addEventListener("pointerleave", early);
		b.addEventListener("pointercancel", stop);
		b.addEventListener("contextmenu", (e) => e.preventDefault());
		b.addEventListener("keydown", (e) => {
			if (e.key !== " " && e.key !== "Enter") return;
			e.preventDefault();
			if (!e.repeat) begin();
		});
		b.addEventListener("keyup", early);
		b.addEventListener("blur", stop);
	}
	label();
	total.cash -= 25000;
	total.held = 24925;
	total.fees = 75;
	write("buy", [["fees", 75], ["position", 24925], ["cash", -25000]]);

	// Headings: each word sits in its own clip. The heading keeps its full text for screen readers.
	for (const h of document.querySelectorAll("h2")) {
		const words = h.textContent.trim().split(/\s+/);
		h.setAttribute("aria-label", words.join(" "));
		h.replaceChildren(
			...words.flatMap((word, i) => {
				const clip = document.createElement("span");
				const inner = document.createElement("span");
				clip.className = "w";
				clip.setAttribute("aria-hidden", "true");
				inner.textContent = word;
				inner.style.setProperty("--i", i);
				clip.append(inner);
				return i ? [" ", clip] : [clip];
			}),
		);
	}
	// The code sample: coloured by a small tokenizer, one line at a time
	const code = $("code");
	const lines = code.textContent.split("\n");
	const sent = lines.findIndex((l) => l.includes("return [Intent"));
	code.replaceChildren(
		...lines.map((line, i) => {
			const row = document.createElement("span");
			row.className = i >= sent && i < sent + 3 ? "ln out" : "ln";
			row.style.setProperty("--i", i);
			for (const [part] of line.matchAll(/"[^"]*"|[A-Za-z_]\w*|\d+|\s+|./g)) {
				const s = document.createElement("span");
				if (/^"/.test(part)) s.className = "s";
				else if (/^(class|def|if|return)$/.test(part)) s.className = "k";
				else if (/^(Strategy|Intent|Momentum|on_candle|len|candles_for)$/.test(part)) s.className = "f";
				else if (/^\d/.test(part)) s.className = "n";
				s.textContent = part;
				row.append(s);
			}
			return row;
		}),
	);
	const seen = new IntersectionObserver(
		(all) => {
			for (const e of all) {
				if (!e.isIntersecting) continue;
				e.target.classList.add("in");
				seen.unobserve(e.target);
			}
		},
		{ threshold: 0.35 },
	);
	for (const el of document.querySelectorAll("h2,.code")) seen.observe(el);

	// The real screenshot starts at the size the film ended with, then settles into its frame
	const product = $("product");
	const screen = product.querySelector(".screen");
	const place = () => {
		if (still || !root.classList.contains("gl")) return;
		const top = product.getBoundingClientRect().top;
		product.classList.toggle("live", top <= 1);
		if (top > 1) return;
		const t = Math.min(1, -top / (innerHeight * 0.85));
		const k = t * t * (3 - 2 * t);
		const wide = innerWidth / screen.offsetWidth;
		const drift = innerHeight / 2 - (screen.offsetTop + screen.offsetHeight / 2);
		product.style.setProperty("--k", k.toFixed(4));
		product.style.setProperty("--s", (wide + (1 - wide) * k).toFixed(4));
		product.style.setProperty("--y", `${(drift * (1 - k)).toFixed(1)}px`);
		product.style.setProperty("--o", Math.max(0, (k - 0.6) / 0.4).toFixed(3));
	};
	addEventListener("scroll", place, { passive: true });
	addEventListener("resize", place);
	document.fonts.ready.then(() => requestAnimationFrame(place));
})();
