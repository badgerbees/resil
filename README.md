# ReSil

**ReSil helps hardware engineers design and verify replacements for chips that are no longer manufactured.** It uses AI to turn a chip's public specs into a digital circuit and runs independent checks on how that circuit behaves. Makers, students, and anyone curious about hardware can try it too.

[Watch the demo](https://youtu.be/tBNQItUu31U) · [Try it locally](#try-it-locally) · [See the FPGA results](#what-the-z80-run-produced)

## How it works

1. **Describe what the chip does.** A public specification defines the inputs and the outputs or behavior to expect.
2. **Generate a circuit.** An AI model writes a candidate in SystemVerilog, a language for describing hardware.
3. **Check and revise.** ReSil checks the code, simulates the circuit, measures test coverage, looks for disagreements with the reference, and checks whether the circuit can be built for an FPGA. When a check fails, the model receives a short report and can try again. The reference design and private test logs stay with the verifier.

The output is a circuit design and a report engineers can inspect. In our Manchester codec benchmark, the first design matched **931 out of 931 simulation cycles**. Formal verification still found a case where the circuit disagreed with the reference. The repaired design passed all five checks.

## Try it locally

You need **Python 3.11 or later** and **Docker running in Linux-container mode**. Run these commands from the repository root.

```sh
docker build -f docker/Dockerfile -t resil:phase1 .
docker run --rm --network none resil:phase1
python run_clone.py --target mil_std_1553b --demo
```

The Docker smoke test checks the toolchain. The last command runs a scripted Manchester codec demo with saved candidates so you can see a failed attempt and a passing repair. Both run without an API key. The demo writes its results under `logs/runs/`.

### Run a live Z80 reconstruction

Set `OPENAI_API_KEY` in your shell or copy [`.env.example`](.env.example) to `.env` and fill in the key locally. Keep Docker running and use the image built above.

```sh
python -m targets.z80_slice.trial --live --attempts 4
```

This mode makes paid model requests to generate and revise the Z80 blocks. See the [Z80 guide](targets/z80_slice/README.md) to run the integration test on the generated circuits.

## What the Z80 run produced

The three rebuilt blocks ran an **11-instruction Z80 program in simulation** with the expected results. We mapped the design onto a **Lattice iCE40 FPGA**. These images show the generated circuit, where its logic fits on the FPGA, and how that logic is wired together.

| Circuit schematic | FPGA placement | FPGA routing |
| --- | --- | --- |
| [![Schematic of the rebuilt Z80 execution slice](docs/images/01-circuit-schematic.png)](docs/images/01-circuit-schematic.png) | [![Logic cells placed on a Lattice iCE40 FPGA](docs/images/02-fpga-placement.png)](docs/images/02-fpga-placement.png) | [![Signal routes between logic cells on the FPGA](docs/images/03-fpga-routing.png)](docs/images/03-fpga-routing.png) |

The demo covers a **Z80 execution slice** and its tested instructions. The FPGA images show the result of mapping that design.

## Benchmarks

| Target | What we checked |
| --- | --- |
| [MIL-STD-1553B](targets/mil_std_1553b/README.md) | Manchester codec and a scoped digital controller |
| [ARINC 429](targets/arinc_429/README.md) | Digital transmit and receive blocks, including framing and parity |
| [Z80 execution slice](targets/z80_slice/README.md) | Arithmetic unit, register bank, instruction decoder, and how they work together |

The recorded live benchmark costs total **$0.08729 in model API spend**, including the Manchester codec trial. [Benchmark sign-off](targets/z80_slice/signoff.md)

## Optional integrations

Base ReSil runs from the command line. These integrations add more ways to run or inspect it.

| Integration | What it adds |
| --- | --- |
| [OpenClaw](openclaw_integration/README.md#2-add-openclaw-chat-optional) | Start runs and check their progress from chat, as shown in the video. |
| [NVIDIA OpenShell](openclaw_integration/README.md#1-set-up-the-openshell-lab) | Run the lab worker in a sandbox and record evidence of the policy it enforces. |
| [Sentry](openclaw_integration/README.md#sentry-agent-tracing) | Inspect model calls, token usage, cost, and verification steps in a trace. |

ReSil uses **Python** and **Docker** to run the workflow, the **OpenAI API** to generate candidates, **Verilator** and **cocotb** for simulation, **SymbiYosys** and **Z3** for formal checks, and **Yosys** and **nextpnr** for FPGA synthesis, placement, and routing.
