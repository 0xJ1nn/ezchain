// SPDX-License-Identifier: AGPL-3.0-or-later
import { Coin, chainIcon, type CoinSize } from "./coin";
import styles from "./asset-label.module.css";

export function AssetLabel({
	symbol,
	name,
	chain,
	chainName,
	venue,
	bridged,
	size = "md",
	color,
}: {
	symbol: string;
	name: string;
	chain?: string | null;
	chainName?: string;
	venue?: string;
	bridged?: string;
	size?: CoinSize;
	color?: string;
}) {
	const icon = chainIcon(chain);
	const label = venue ?? chainName ?? (chain ? chain : null);
	return (
		<span className={styles.asset} data-testid="asset-label">
			<Coin
				symbol={symbol}
				name={name}
				chain={chain}
				chainName={chainName}
				venue={venue}
				bridged={bridged}
				size={size}
				color={color}
			/>
			<span>
				<b className={styles.name}>{name}</b>
				<span className={styles.where}>
					<span>{symbol}</span>
					{label && (
						<>
							<span aria-hidden="true">·</span>
							<span className={styles.chip}>
								{icon && !venue ? (
									// eslint-disable-next-line @next/next/no-img-element -- exported brand mark
									<img src={icon} alt="" width={12} height={12} />
								) : null}
								{label}
							</span>
						</>
					)}
					{bridged && <span className={styles.bridged}>Bridged · {bridged}</span>}
				</span>
			</span>
		</span>
	);
}
