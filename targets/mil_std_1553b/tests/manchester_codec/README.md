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

The deliberate mismatch command exits 1. Its JSON contains the first five failing cycles and a SHA-256 hash of the first differing signal, expected value, and observed value. Formal remains `pending` for both candidates. Timing closure and board/host qualification are tracked separately from synthesis and simulation.

These commands are for the trusted verifier, which compiles the private oracle in its own simulation build and passes the sampled pin results to the candidate scoreboard. Agent processes receive the result JSON and approved public inputs. The trusted repository mount is private to the verification job.

Additional directed passing fixtures can be supplied with `--fixture path/to/fixture.json`. Follow the sparse replay format in the public spec. The simulator runs all intervening clocks and checks the fixture expectations against the reference before grading the candidate. For a directed cocotb regression, use `codec_bench.py` as the driver, monitor, and scoreboard entry point.
