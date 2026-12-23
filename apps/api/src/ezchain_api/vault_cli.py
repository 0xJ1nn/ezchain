# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ``ezchain-vault`` command: the executor's CLI plus the chains it may sign for.

The executor holds the key and may not import a venue package, so the chain decoders are
handed to it here, in the layer that may see both. This module opens no database and no
HTTP server; the signer process is the executor's own code.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence

from ezchain_core import TransactionDecoder


def solana_decoders(max_priority_fee_lamports: int) -> dict[str, TransactionDecoder]:
    """The native decoders this build can sign with: Solana swaps through Jupiter."""
    from ezchain_adapters.chains.solana_swap import SOLANA_CHAIN, SolanaSwapDecoder

    return {SOLANA_CHAIN: SolanaSwapDecoder(max_priority_fee_lamports=max_priority_fee_lamports)}


def main(argv: Sequence[str] | None = None) -> int:
    from ezchain_executor.vault_cli import main as executor_main

    return executor_main(argv, decoders=solana_decoders)


if __name__ == "__main__":
    sys.exit(main())
