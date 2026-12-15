// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// A second renderer of the shared trade chart: the component-gallery surface
// imports it directly and supplies fixture bars, a formatter and no exit lines.
// It proves the chart is renderable outside the trade screen without copying
// any chart source.

import { TradeChart } from "@ezchain/ui";
import { fixtureCandles } from "@/lib/candle-fixtures";
import { formatPrice } from "@/lib/live-format";

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";

export function TradeChartDemo() {
	return (
		<TradeChart
			candles={fixtureCandles("solana", BONK_MINT, "5m", 64).candles}
			symbol="BONK"
			timeframe="5m"
			type="candles"
			showEma20
			showEma50
			showVolume
			showAth
			entry={null}
			markers={[]}
			lines={{ stop: null, targets: [], trail: null }}
			formatPrice={formatPrice}
		/>
	);
}
