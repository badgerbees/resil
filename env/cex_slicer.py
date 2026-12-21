"""Format structured output mismatches without exposing a waveform."""

import hashlib
import json


MAX_FAILING_CYCLES = 5


def slice_counterexample(mismatches):
    rows = sorted(mismatches, key=lambda row: row["cycle"])[:MAX_FAILING_CYCLES]
    if not rows:
        return None, None

    first = rows[0]
    signal = min(first["expected"])
    signature = [signal, first["expected"][signal], first["observed"][signal]]
    error_hash = hashlib.sha256(json.dumps(signature, separators=(",", ":")).encode()).hexdigest()

    lines = ["Cycle | Inputs | Expected | Got | Diff_Bits"]
    for row in rows:
        expected = row["expected"]
        observed = row["observed"]
        diff_bits = {signal: f"0b{value ^ observed[signal]:b}" for signal, value in expected.items()}
        fields = [row["inputs"], expected, observed, diff_bits]
        lines.append(" | ".join([str(row["cycle"]), *(_format_pins(pins) for pins in fields)]))
    return "\n".join(lines), error_hash


def _format_pins(pins):
    return ", ".join(f"{signal}={value}" for signal, value in sorted(pins.items()))
