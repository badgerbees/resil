# Z80 execution slice

The [port contract](spec/port_spec.md) covers three independent modules and an instruction-level integration wrapper. The target reuses ReSil's deterministic gate helpers, pyUVM scoreboard, counterexample slicer, OpenAI router, and budget ledger. The target supplies its own replay and formal properties.

## Offline verification

Run from the repository root in PowerShell with the existing Phase 1 image.

```powershell
$dest = (New-Item -ItemType Directory -Force logs/runs/z80-slice/offline).FullName
$repo = "type=bind,source=$($PWD.Path),target=/workspace,readonly"
$out = "type=bind,source=$dest,target=/output"
foreach ($block in @('z80_alu', 'z80_regs', 'z80_decoder')) {
    docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 --mount $repo --mount $out resil:phase1 python -m targets.z80_slice.bench --block $block --output "/output/$block.json"
    if ($LASTEXITCODE -ne 0) { throw "Verification failed for $block" }
}
docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 --mount $repo resil:phase1 python -m targets.z80_slice.tests.check_integration
```

The formal gate checks port equivalence at depth six after the mandatory first reset edge. Z3 receives arbitrary inputs after reset. The separate cover task reaches three block-specific goals. The ALU replay combines directed boundary values and seeded random samples, the decoder sweeps all 256 opcodes, and the register replay checks data retention, writes, reset and pair order.

## Live blind reconstruction

```powershell
python -m targets.z80_slice.trial --live --attempts 4
docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 --mount $repo resil:phase1 python -m targets.z80_slice.tests.check_integration --live-results logs/runs/z80-slice/live
```

The proposal loop sends the two public contract files and compact verifier feedback. It starts each block with an empty candidate. Reference RTL is only mounted in the offline capture job. The separate offline grading job receives sampled outputs and compiled RTLIL for formal checks. The model receives neither artifact. The shared router applies the project's existing cost and retry caps. Winning and improving proposals use the repository's existing trace ledger.

The [sign-off](signoff.md) records the baseline and live results and compares them with the prior two targets.
