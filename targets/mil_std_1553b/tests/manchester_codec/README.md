# Offline codec verification

Run the PR 2 suite from the repository root in PowerShell.

```powershell
docker run --rm --network none --env PYTHONDONTWRITEBYTECODE=1 --mount "type=bind,source=$($PWD.Path),target=/workspace,readonly" resil:phase1 python -m unittest discover -s targets/mil_std_1553b/tests/manchester_codec -v
```

Run either candidate directly to print the structured gate result.

```powershell
$mount = "type=bind,source=$($PWD.Path),target=/workspace,readonly"
$candidates = "targets/mil_std_1553b/tests/manchester_codec/candidates"
docker run --rm --network none --env PYTHONDONTWRITEBYTECODE=1 --mount $mount resil:phase1 python -m env.legacy_env --candidate "$candidates/pass_candidate.sv"
docker run --rm --network none --env PYTHONDONTWRITEBYTECODE=1 --mount $mount resil:phase1 python -m env.legacy_env --candidate "$candidates/broken_candidate.sv" --source "$candidates/pass_candidate.sv"
```

The deliberate mismatch command exits 1. Its JSON contains up to five failing cycles and a SHA-256 hash of the first differing signal, expected value, and observed value. Later gates are skipped on a scoreboard failure. Timing closure and board/host qualification are tracked separately from synthesis and simulation.

These commands are for the trusted verifier, which compiles the private oracle in its own simulation build and passes the sampled pin results to the candidate scoreboard. Agent processes receive the result JSON and approved public inputs. The trusted repository mount is private to the verification job.

Additional directed passing fixtures can be supplied with `--fixture path/to/fixture.json`. Follow the sparse replay format in the public spec. The simulator runs all intervening clocks and checks the fixture expectations against the reference before grading the candidate. For a directed cocotb regression, use `codec_bench.py` as the driver, monitor, and scoreboard entry point.

## Phase 3 reconstruction trial

From the repository root, run the scripted end-to-end trial or opt in to a live trial.

```powershell
python -m unittest discover -s tests -v
python run_clone.py --target mil_std_1553b --demo
python run_clone.py --target mil_std_1553b --live
```

The demo makes no API calls. It uses public regression RTL to show a repeated failure, escalation, and a passing repair. Live mode reads `OPENAI_API_KEY` from the environment or `.env`. It reserves Standard-rate input, cache-write, and maximum output spend before submission using the local SQLite ledger in `logs/`. Keep that ledger across runs to retain the project cap. Allow one initial proposal and up to eight repairs. A repeated nonempty simulator error hash from two consecutive Sol proposals triggers one Astra attempt.

Each run exports its gate results, candidate iterations, and passing RTL under `logs/runs/`. Live runs append passing or improving candidates to `logs/winning_traces.jsonl`. Scripted runs keep their example records in a separate per-run file. The oracle compiler runs in its own network-disabled container. The grading container takes the sampled reference, public test harness, and candidate. Only selected pin observations, the public interface, coverage goals, and compact comparison results reach the provider. The seeded TX fixture and the reset/recovery regression remain in the verification suite.

The benchmark establishes agreement with the v1.0 protocol model for the tested cycles. Formal proof, physical FPGA timing, and chip-specific compatibility have distinct acceptance steps.

## Phase 4 formal sign-off

After simulation and coverage pass, SymbiYosys proves sequential equivalence on `tx_manch`, `rx_valid`, and `rx_bit` against the compiled v1.0 reference. It separately checks that reset clears the outputs and that receive-valid pulses last one clock. The proof assumes reset on the first sampled edge and leaves subsequent inputs unconstrained. The Z3 cover job uses a directed input sequence to witness all five named reachability goals within 101 solver steps. Both jobs must pass before Yosys mapping receives a verdict. The proof races Z3 k-induction and ABC PDR and records the winning engine. Reachable failing witnesses are sliced at the public miter pins before any result leaves the verifier.

`run_clone.py` writes `signoff.md` alongside the best candidate and its verification JSON. To render the report for a saved candidate directly, pass its verifier result to the offline reporter.

```powershell
python -m agents.reporter --verification path/to/verification.json --candidate path/to/manchester_codec.sv --out path/to/signoff.md
```

The trusted probe compiles the reference into temporary RTLIL. Only the trusted offline verifier consumes that artifact. The provider sees the same pin-only evidence and bounded counterexamples as before. The report preserves the distinction between digital model equivalence, FPGA timing closure, and board/host qualification.
