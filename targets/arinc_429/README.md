# ARINC 429 target

The two blocks implement the digital protocol-model contract documented in [port_spec.md](spec/port_spec.md). The target-specific `bench` adapter reuses ReSil's existing lint, coverage, synthesis, pyUVM scoreboard, and counterexample formatting code. It supplies a 1 MHz driver and ARINC-specific formal miters. The target-specific `trial` entry point uses the existing model router and budget ledger. All changes live under this target.

## Offline verification

From the repository root in PowerShell:

```powershell
$dest = (New-Item -ItemType Directory -Force logs/runs/arinc429-generalization).FullName
$repo = "type=bind,source=$($PWD.Path),target=/workspace,readonly"
$out = "type=bind,source=$dest,target=/output"
foreach ($block in @('arinc429_tx', 'arinc429_rx_parity')) {
    docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 --mount $repo --mount $out resil:phase1 python -m targets.arinc_429.bench --block $block --output "/output/$block.json"
    if ($LASTEXITCODE -ne 0) { throw "Verification failed for $block" }
}
docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 --mount $repo resil:phase1 python -m targets.arinc_429.tests.check_interop
```

The trusted standalone check verifies both reference and candidate in one tool container. Equivalence leaves digital inputs unconstrained after an initial synchronous reset. The baseline proof also asserts correspondence of the internal progress counters and accumulated word to strengthen induction. Z3 cover jobs witness the TX polarities and gap, and the RX valid, parity-error, and invalid-line paths.

## Live trial and comparison

```powershell
python -m targets.arinc_429.trial --live --attempts 2
python -m targets.arinc_429.signoff --mil logs/runs/mil-std-1553b-controller --arinc logs/runs/arinc429-generalization --codec-run logs/runs/20261222T135030348647Z/run.json --live-run logs/runs/arinc429-generalization/live/live-run.json --output logs/runs/arinc429-generalization/signoff.md
```

The live entry point reads the configured API key through the original ReSil configuration. It runs the oracle probe in a trusted offline container, sends selected public pin samples to the model, and checks proposed RTL in a separate offline container using only the sampled and compiled reference artifacts. Live candidates use pin-only equivalence. Any live failures are reported separately from the offline baseline. The comparison takes the preserved MIL-STD-1553B controller reports as inputs, so it works from this branch without importing changes to `main`’s existing target.
