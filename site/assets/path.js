// SPDX-License-Identifier: AGPL-3.0-or-later
// The order path: made-up orders cross six glass gates. Two switches change what the gates refuse.
(() => {
	const canvas = document.getElementById("path-canvas");
	const g = canvas?.getContext("2d");
	if (!g) return;
	const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
	const log = document.getElementById("log");
	const labels = [...document.querySelectorAll(".gates li")];
	const GATES = [0.09, 0.254, 0.418, 0.582, 0.746, 0.91];
	const SYMBOLS = ["SOL", "ETH", "BNB", "AVAX", "SUI", "POL"];
	const GREEN = "46,230,160";
	const BLUE = "111,211,255";
	const RED = "255,92,124";
	const lit = GATES.map(() => ({ v: 0, c: GREEN }));
	const state = { kill: false, feed: false };
	const orders = [];
	const sparks = [];
	let count = 0;
	let next = 0.2;
	let w = 0;
	let h = 0;
	let running = false;
	let before = 0;

	for (const id of ["kill", "feed"]) {
		const b = document.getElementById(id);
		b.addEventListener("click", () => {
			state[id] = !state[id];
			b.setAttribute("aria-checked", String(state[id]));
			document.getElementById("path").classList.toggle(id, state[id]);
			next = Math.min(next, 0.15);
			if (still) frame(1.2);
		});
	}
	const say = (o, code) => {
		const li = document.createElement("li");
		li.className = code ? "no" : "yes";
		const what = document.createElement("span");
		what.textContent = `${o.side} ${o.symbol} $${o.usd}`;
		const how = document.createElement("b");
		how.textContent = code || "3 rows written";
		li.append(what, how);
		log.prepend(li);
		while (log.children.length > 4) log.lastChild.remove();
	};
	const spawn = () => {
		count += 1;
		const side = count % 3 === 0 ? "sell" : "buy";
		orders.push({ x: -0.04, y: 0, vy: 0, side, symbol: SYMBOLS[count % SYMBOLS.length], usd: 25 * (1 + ((count * 7) % 12)), gate: 0, dead: 0, wait: 0, lane: ((count * 37) % 5) / 5 - 0.4 });
	};
	// The same two rules as the app: the kill switch refuses buys, a missing price refuses the quote
	const refuse = (o, gate) => {
		if (gate === 1 && state.kill && o.side === "buy") return "KILL_SWITCH_ACTIVE";
		if (gate === 2 && state.feed) return "NO_QUOTE";
		return "";
	};
	const move = (dt) => {
		next -= dt;
		if (next <= 0) {
			spawn();
			next = 0.85;
		}
		for (const o of orders) {
			if (o.dead) {
				o.dead += dt;
				o.vy += dt * 1.5;
				o.y += o.vy * dt;
				o.x -= dt * 0.03;
				continue;
			}
			if (o.wait > 0) {
				o.wait -= dt;
				continue;
			}
			o.x += dt * 0.2;
			if (o.gate < 6 && o.x >= GATES[o.gate]) {
				const code = refuse(o, o.gate);
				lit[o.gate].v = 1;
				lit[o.gate].c = code ? RED : o.side === "buy" ? GREEN : BLUE;
				if (code) {
					o.dead = 0.001;
					o.vy = -0.18;
					say(o, code);
					for (let i = 0; i < 16; i++) sparks.push({ x: o.x, y: o.lane * 0.3, a: (i / 16) * 6.28, r: 0, l: 1, c: RED });
				} else if (o.gate === 5) {
					say(o, "");
					o.done = true;
					for (let i = -1; i < 2; i++) sparks.push({ x: o.x, y: o.lane * 0.3, row: i, r: 0, l: 1, c: o.side === "buy" ? GREEN : BLUE });
				} else o.wait = 0.05;
				o.gate += 1;
			}
		}
		for (let i = orders.length - 1; i >= 0; i--) if (orders[i].done || orders[i].dead > 1.6) orders.splice(i, 1);
		for (let i = sparks.length - 1; i >= 0; i--) {
			sparks[i].r += dt;
			sparks[i].l -= dt * 1.15;
			if (sparks[i].l <= 0) sparks.splice(i, 1);
		}
		for (const l of lit) l.v = Math.max(0, l.v - dt * 1.5);
	};
	const paint = () => {
		const small = w < 700;
		const mid = h * 0.5;
		g.clearRect(0, 0, w, h);
		// The rail of light that every order follows
		const beam = g.createLinearGradient(0, 0, w, 0);
		beam.addColorStop(0, "rgba(255,255,255,0)");
		beam.addColorStop(0.12, "rgba(255,255,255,.16)");
		beam.addColorStop(0.88, "rgba(255,255,255,.16)");
		beam.addColorStop(1, "rgba(255,255,255,0)");
		g.fillStyle = beam;
		g.fillRect(0, mid - 0.5, w, 1);
		const pw = small ? 17 : Math.min(62, w * 0.038);
		const ph = h * 0.36;
		const lean = pw * 0.55;
		const pane = (i, front) => {
			const x = GATES[i] * w;
			const l = lit[i];
			g.save();
			g.beginPath();
			const a = front ? x : x - pw;
			g.moveTo(a, mid - ph - (front ? 0 : lean));
			g.lineTo(a + pw, mid - ph + (front ? lean : 0));
			g.lineTo(a + pw, mid + ph + (front ? lean : 0));
			g.lineTo(a, mid + ph - (front ? 0 : lean));
			g.closePath();
			const f = g.createLinearGradient(a, mid - ph, a + pw, mid + ph);
			f.addColorStop(0, `rgba(${l.c},${0.13 + l.v * 0.4})`);
			f.addColorStop(0.42, `rgba(255,255,255,${0.035 + l.v * 0.08})`);
			f.addColorStop(1, `rgba(${l.c},${0.05 + l.v * 0.3})`);
			g.fillStyle = f;
			g.fill();
			// Only the outer edge is drawn, so the two halves read as one sheet of glass
			const top = mid - ph + (front ? lean : -lean);
			const low = mid + ph + (front ? lean : -lean);
			const out = front ? a + pw : a;
			const seam = front ? a : a + pw;
			g.beginPath();
			g.moveTo(seam, mid - ph);
			g.lineTo(out, top);
			g.lineTo(out, low);
			g.lineTo(seam, mid + ph);
			g.lineWidth = 1.25;
			g.strokeStyle = l.v > 0.02 ? `rgba(${l.c},${0.34 + l.v * 0.66})` : "rgba(255,255,255,.34)";
			g.stroke();
			g.restore();
		};
		const glow = (x, y, r, c, a) => {
			const s = g.createRadialGradient(x, y, 0, x, y, r);
			s.addColorStop(0, `rgba(${c},${a})`);
			s.addColorStop(1, `rgba(${c},0)`);
			g.fillStyle = s;
			g.fillRect(x - r, y - r, r * 2, r * 2);
		};
		GATES.forEach((x, i) => {
			if (lit[i].v > 0.02) glow(x * w, mid, ph * 1.5, lit[i].c, lit[i].v * 0.2);
			pane(i, false);
		});
		for (const o of orders) {
			const x = o.x * w;
			const y = mid + (o.lane * 0.3 + o.y) * h * 0.7;
			const c = o.dead ? RED : o.side === "buy" ? GREEN : BLUE;
			const a = o.dead ? Math.max(0, 1 - o.dead / 1.5) : 1;
			if (!o.dead) {
				const tail = small ? 60 : 190;
				const t = g.createLinearGradient(x - tail, 0, x, 0);
				t.addColorStop(0, `rgba(${c},0)`);
				t.addColorStop(1, `rgba(${c},.6)`);
				g.fillStyle = t;
				g.fillRect(x - tail, y - 1.5, tail, 3);
			}
			glow(x, y, small ? 28 : 58, c, 0.42 * a);
			const text = small ? o.symbol : `${o.side} ${o.symbol}`;
			g.font = `600 ${small ? 11 : 15}px Geist, sans-serif`;
			const tw = g.measureText(text).width + (small ? 14 : 28);
			const th = small ? 22 : 34;
			g.globalAlpha = a;
			g.fillStyle = "#0a0f16";
			g.beginPath();
			g.roundRect(x - tw / 2, y - th / 2, tw, th, th / 2);
			g.fill();
			g.fillStyle = `rgba(${c},.18)`;
			g.fill();
			g.strokeStyle = `rgba(${c},.95)`;
			g.lineWidth = 1.25;
			g.stroke();
			g.fillStyle = "#fff";
			g.textAlign = "center";
			g.textBaseline = "middle";
			g.fillText(text, x, y + 0.5);
			g.globalAlpha = 1;
		}
		GATES.forEach((_, i) => pane(i, true));
		for (const s of sparks) {
			g.fillStyle = `rgba(${s.c},${s.l})`;
			const y = mid + s.y * h * 0.7;
			if (s.row === undefined) g.fillRect(s.x * w + Math.cos(s.a) * s.r * 130 - 1.5, y + Math.sin(s.a) * s.r * 130 + s.r * s.r * 90, 3, 3);
			else {
				// Three ledger rows slide out of the journal gate
				const len = small ? 20 : 74;
				g.beginPath();
				g.roundRect(s.x * w + 10 + s.r * (small ? 16 : 52), y + s.row * (small ? 9 : 15) * Math.min(1, s.r * 5) - 3, len * Math.min(1, s.r * 4), small ? 4 : 6, 3);
				g.fill();
			}
		}
		labels.forEach((el, i) => el.style.setProperty("--l", lit[i].v.toFixed(2)));
	};
	const fit = () => {
		const d = Math.min(devicePixelRatio || 1, 2);
		w = canvas.clientWidth;
		h = canvas.clientHeight;
		if (canvas.width !== Math.round(w * d) || canvas.height !== Math.round(h * d)) {
			canvas.width = Math.round(w * d);
			canvas.height = Math.round(h * d);
		}
		g.setTransform(d, 0, 0, d, 0, 0);
	};
	// One still frame for people who asked for less motion: the state after a few seconds
	const frame = (seconds) => {
		fit();
		for (let t = 0; t < seconds; t += 0.02) move(0.02);
		paint();
	};
	const tick = (now) => {
		if (!running) return;
		const dt = Math.min(0.05, (now - before) / 1000);
		before = now;
		fit();
		move(dt);
		paint();
		requestAnimationFrame(tick);
	};
	if (still) {
		frame(6);
		addEventListener("resize", () => frame(0));
		return;
	}
	for (let t = 0; t < 9; t += 0.02) move(0.02);
	new IntersectionObserver(([e]) => {
		if (e.isIntersecting && !running) {
			running = true;
			before = performance.now();
			requestAnimationFrame(tick);
		} else if (!e.isIntersecting) running = false;
	}).observe(canvas);
})();
