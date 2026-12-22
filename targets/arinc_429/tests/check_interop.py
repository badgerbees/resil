"""Feed the actual transmitted pin samples into the receiver at 1 MHz."""

from pathlib import Path
from tempfile import TemporaryDirectory

from targets.arinc_429.bench import BLOCKS, TARGET, simulate
from targets.arinc_429.tests.vectors import _tx_case, parity_word


def main():
    words = (0x80000096, 0x7BA12C81)
    inputs, _ = _tx_case(words)
    with TemporaryDirectory(prefix="resil-arinc-link-") as tmp:
        work = Path(tmp)
        transmit = "arinc429_tx"
        receive = "arinc429_rx_parity"
        tx = simulate(TARGET / "rtl" / f"{transmit}.sv", work / "tx", inputs, BLOCKS[transmit]["outputs"])["observed"]
        pin_stream = [{"rst_n": source["rst_n"], "rx_hi": pin["tx_hi"], "rx_lo": pin["tx_lo"]}
                      for source, pin in zip(inputs, tx, strict=True)]
        rx = simulate(TARGET / "rtl" / f"{receive}.sv", work / "rx", pin_stream, BLOCKS[receive]["outputs"])["observed"]
    assert len(rx) == len(inputs) and not any(row["line_err"] or row["parity_err"] for row in rx)
    assert [(cycle, row["word_data"]) for cycle, row in enumerate(rx) if row["word_valid"]] == [
        (320, parity_word(words[0])), (680, parity_word(words[1]))]
    print(f"TX-to-RX interoperability passed on {len(rx)} samples, with the exact 40-tick gap between words.")


if __name__ == "__main__":
    main()
