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


def slice_formal_vcd(path, *, miter="codec_formal", inputs=("rst_n", "rx_manch", "tx_bit", "tx_valid"),
                     outputs=("rx_bit", "rx_valid", "tx_manch"), expected_prefix="expected", observed_prefix="observed"):
    """Read only the selected miter pins from a trusted formal witness."""
    pins = set(inputs) | {f"{side}_{pin}" for side in (expected_prefix, observed_prefix) for pin in outputs}
    identifiers, scopes, values, edges, snapshots = {}, [], {}, {}, []

    def snapshot():
        if "smt_step" in values:
            edges[values["smt_step"]] = dict(values)
        elif "clk" in values:
            snapshots.append(dict(values))

    with path.open(encoding="utf-8") as stream:
        for line in stream:
            fields = line.split()
            if not fields:
                continue
            if fields[0] == "$scope":
                scopes.append(fields[2])
            elif fields[0] == "$upscope":
                scopes.pop()
            elif fields[0] == "$var":
                symbol, name = fields[3:5]
                if (scopes == [miter] and name in pins | {"clk"}) or (not scopes and name == "smt_step"):
                    identifiers.setdefault(symbol, []).append(name)
            elif fields[0] == "$enddefinitions":
                break
        for line in stream:
            fields = line.split()
            if not fields:
                continue
            token = fields[0]
            if token.startswith("#"):
                snapshot()
            elif token.startswith(("0", "1")):
                for name in identifiers.get(token[1:], ()):
                    values[name] = int(token[0])
            elif token.startswith("b") and len(fields) == 2 and set(token[1:]) <= {"0", "1"}:
                for name in identifiers.get(fields[1], ()):
                    values[name] = int(token[1:], 2)
            elif token.startswith(("x", "z")):
                for name in identifiers.get(token[1:], ()):
                    values.pop(name, None)
        snapshot()

    rows = []
    if edges:
        pairs = [(edge - 1, edges.get(edge - 1, {}), sample) for edge, sample in sorted(edges.items())]
    else:
        rising = [(low, high) for low, high in zip(snapshots, snapshots[1:]) if not low["clk"] and high["clk"]]
        pairs = [(cycle, low, high) for cycle, (low, high) in enumerate(rising)]
    for cycle, previous, sample in pairs:
        if not set(inputs) <= previous.keys() or not pins <= sample.keys():
            continue
        differing = [pin for pin in outputs if sample[f"{expected_prefix}_{pin}"] != sample[f"{observed_prefix}_{pin}"]]
        if differing:
            rows.append({"cycle": cycle, "inputs": {pin: previous[pin] for pin in inputs},
                         "expected": {pin: sample[f"{expected_prefix}_{pin}"] for pin in differing},
                         "observed": {pin: sample[f"{observed_prefix}_{pin}"] for pin in differing}})
            if len(rows) == MAX_FAILING_CYCLES:
                break
    return slice_counterexample(rows)
