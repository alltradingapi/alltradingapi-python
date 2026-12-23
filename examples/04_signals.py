"""Signals and market analysis for Quotex, Pocket Option and Binolla.

Run:
    pip install alltradingapi
    python examples/04_signals.py

Needs ATA_API_KEY, or one key per product (e.g. ATA_KEY_QUOTEX_SIGNALS,
ATA_KEY_POCKET_ANALYZER_V4, ATA_KEY_BINOLLA_ANALYZER_V4).
"""

from __future__ import annotations

from alltradingapi import ALLError, Analysis, Client, MaintenanceError

ASSET = "EURUSD_otc"


def show(name: str, read: Analysis) -> None:
    if read.success:
        print(f"{name}: {read.direction} ({read.confidence:g}%) {read.reason}")
    else:
        print(f"{name}: no read - {read.message}")


def main() -> None:
    with Client() as ata:
        reads = {
            "Quotex signal": lambda: ata.signal(ASSET, timeframe="1m"),
            "Pocket Option analyzer": lambda: ata.pocket.analyzer(ASSET),
            "Binolla analyzer": lambda: ata.binolla.analyzer(ASSET),
        }
        for name, read in reads.items():
            try:
                show(name, read())
            except MaintenanceError as exc:
                print(f"maintenance, try again in {exc.retry_after} s")
                return
            except ALLError as exc:
                print(f"{name}: {exc.message}")


if __name__ == "__main__":
    main()
