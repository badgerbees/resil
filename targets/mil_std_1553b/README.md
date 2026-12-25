# Integrated digital BC/RT benchmark

The demo implements an addressed, single-data-word BC-to-RT transfer. The BC sends a command and one data word. An addressed RT acknowledges a valid transfer with a status word. The benchmark includes another terminal, unsupported commands, a muted response, and a corrupted data word. The RT records a message error and suppresses its response for the tested bad-data case.

## Interface and evidence

- The four logical blocks are the Manchester codec, 20-bit framer and parity, host register file, and BC/RT control. The integrated transport has independent codec lanes for transmit and receive.
- TX emits the two 72-clock sync halves and the encoded 17 payload/parity bits. RX consumes `rx_line` and a qualified digital `rx_sync_mid`/`rx_sync_data` sideband at 48 MHz. Sync recognition and analog validation belong outside this fixture boundary.
- Frame values use bits 19:17 as a normalized sync token. `110` denotes command/status and `001` denotes data. These tokens select the sync waveform and are separate from the 17 Manchester payload/parity bits.
- The timer uses the data-word parity midpoint and the returned status-sync midpoint. At 48 MHz the benchmark checks the 192–576-clock response window and a 672-clock minimum no-response wait. Receive and status assembly timers have separate local deadlines.
- The compatibility claim is scoped to the benchmark's register map and supported command encodings. Mode commands, broadcast, terminal-to-terminal transfers, multiword transfers, bus redundancy, and electrical qualification require separate scope and evidence.

| Host address | Read | Write |
| --- | --- | --- |
| 0 | BC role bit 5 and RT address bits 4:0 | Update role and address |
| 1 | BC command | Update command |
| 2 | BC payload | Update the outgoing single data word |
| 3 | Sticky done, timeout, and message-error bits 0–2 | Clear set bits with write-one-to-clear. Concurrent events take priority. |
| 4 | Zero | Bit 0 pulses start |
| 5–7 | Zero | Reserved |

An addressed RT supports receive commands with direction bit 0, ordinary subaddresses 1–30, and word count 1. Frames, register behavior, and control have independent trusted reference modules and per-cycle comparisons. Their formal jobs compare the public pins. The integrated formal job checks reset, TX gating, marker separation, and event exclusivity. Integration simulation checks the transport exchange and midpoint timing, including on corrupted and missing responses.

## Reproduce the demo

Run these commands from the repository root in PowerShell. The verifier and exporter run with Docker networking disabled. The visual image adds Graphviz to the base ReSil image.

```powershell
docker build -f docker/Dockerfile.visual -t resil:visual .
$dest = (New-Item -ItemType Directory -Force 'logs/runs/mil-std-1553b-controller').FullName
$source = "type=bind,source=$($PWD.Path),target=/workspace,readonly"
$output = "type=bind,source=$dest,target=/output"
$blocks = 'manchester_codec', 'word_framer_parity', 'csr_regfile', 'bc_rt_fsm', 'mil_std_1553b_top'
foreach ($block in $blocks) {
    docker run --rm --network none --env PYTHONDONTWRITEBYTECODE=1 --mount $source --mount $output resil:phase1 python -m env.controller_verifier --block $block --output "/output/$block.json"
    if ($LASTEXITCODE -ne 0) { throw "Verification failed for $block" }
}
docker run --rm --network none --mount $source --mount $output resil:visual python scripts/export_controller_demo.py /output
```

Open `viewer.html` from the output directory to inspect the gate results and recorded pin transitions. To include the original codec failure and API ledger total, pass `--codec-failure` and `--codec-run` to the exporter with their run JSON paths inside the container. The export includes `signoff.md`, the hierarchy SVG, and mapped codec and controller SVGs. These are netlist schematics, with physical implementation and layout handled separately.
