# ReSil · Trace2Gate

ReSil helps rebuild the digital logic of older chips. Give it a public interface
and a way to check the expected behavior. An AI model writes a candidate in
SystemVerilog, and ReSil tests it in Docker. If a check fails, the model gets a
short explanation it can use to try again.

## Choose what to run

| Setup | What it adds | Install |
| --- | --- | --- |
| **Base ReSil** | Offline verification, scripted repair demo, and optional direct API reconstruction | [Quick start](#quick-start) |
| **OpenShell** | Optional clean-room sandbox, policy proof, and credential broker for the lab CLI | [OpenShell setup](openclaw_integration/README.md#1-set-up-the-openshell-lab) |
| **OpenClaw** | Optional chat and Gateway service for queuing and monitoring jobs in the OpenShell lab | [OpenClaw setup](openclaw_integration/README.md#2-add-openclaw-chat-optional) |
| **Sentry** | Optional agent, model, and verification spans in direct runs or the OpenShell lab | [Sentry setup](#optional-sentry-agent-tracing) |

## Quick start

From the repository root, with Docker running in Linux-container mode:

```sh
docker build -f docker/Dockerfile -t resil:phase1 .
docker run --rm --network none resil:phase1
```

The smoke test checks that the verification tools work. It needs no API key.

To see the repair loop for yourself, run this scripted demo with Python 3.11 or
later. It uses no API calls and writes its results to `logs/runs/`.

```sh
python run_clone.py --demo
```

To let the model propose new logic, set `OPENAI_API_KEY` in the shell or in a
local `.env` using [the example](.env.example), then run a live target:

```sh
python -m targets.z80_slice.trial --live --attempts 4
```

## Verified targets

| Target | Benchmark scope |
| --- | --- |
| [Z80 execution slice](targets/z80_slice/README.md) | ALU, register bank, instruction decoder, and an instruction-sequence smoke test |
| [ARINC 429](targets/arinc_429/README.md) | Digital transmitter and receiver with framing and parity |
| [MIL-STD-1553B](targets/mil_std_1553b/README.md) | Scoped digital BC/RT transfer with four independently checked blocks |

Each target page explains what was tested and how to reproduce the results.

## Optional Sentry Agent Tracing

Install the SDK on the **host** and set your Sentry project DSN in the shell.
For example, in PowerShell:

```powershell
python -m pip install -r requirements-sentry.txt
$env:SENTRY_DSN = Read-Host 'Sentry DSN'
$env:SENTRY_ENVIRONMENT = 'resil-demo'
python -m targets.z80_slice.trial --live --attempts 4
```

Sentry records the prompts, model responses, token usage, cost, and test results.
Leave `SENTRY_DSN` unset to keep tracing off. See the [lab tracing commands](openclaw_integration/README.md#sentry-agent-tracing)
for brokered runs.
