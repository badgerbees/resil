# OpenClaw ReSil Lab

This standalone OpenClaw plugin queues ReSil work, starts its worker as a Gateway service, and reports the results from the existing deterministic verifier. The package leaves both the OpenClaw checkout and ReSil's grading and routing code untouched.

## Setup

Use a supported, security-patched Node release, an OpenClaw distribution with plugin services, Python 3.11+, and Docker Desktop in Linux-container mode on x86-64. The lab uses the existing `resil:phase1` image and reads the live provider key through the existing ReSil configuration. NVIDIA OpenShell runs the blind candidate build. The existing trusted ReSil grader issues all five gate verdicts with networking disabled.

From the ReSil repository root in PowerShell:

```powershell
docker image inspect resil:phase1
& ./openclaw_integration/sandbox/setup_openshell.ps1
docker compose -f openclaw_integration/sandbox/openshell.compose.yaml logs gateway
python -m pip install -r openclaw_integration/requirements.txt
$env:RESIL_LAB_STATE = Join-Path $PWD.Path 'openclaw_integration/.state'
openclaw plugins install --link (Resolve-Path openclaw_integration).Path
openclaw plugins enable resil-lab
openclaw config set plugins.entries.resil-lab.config.repo $PWD.Path
openclaw config set plugins.entries.resil-lab.config.state $env:RESIL_LAB_STATE
openclaw plugins inspect resil-lab --runtime --json
openclaw gateway run
```

Wait for the OpenShell logs to show `Gateway listener bound` on port 17688. The installer downloads and checksum-verifies the official Linux CLI and runs matching OpenShell 0.1.12 Gateway, supervisor, and sandbox images through Docker Desktop. The local OpenShell control plane listens on loopback and is for a trusted single-user machine. The Gateway service has the Docker socket. Individual sandbox workloads have no Docker socket or host repository mount. [NVIDIA OpenShell container deployment](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/gateways/container-deployment)

The OpenClaw Gateway process needs access to Docker and Python. For an existing background service, set the plugin config keys `repo`, `state`, and optionally `python` to absolute paths. Restart the Gateway after installing. Use a dedicated lab agent with only the optional `resil_intake` tool enabled for intake. The proposal worker calls the shared ReSil router with public contracts and curated memory. It never delegates proposal generation to a general-purpose agent with host tools.

## 30-second OpenShell policy demo

Run once after the Gateway listener is ready. Warm the images before recording.

```powershell
python -m openclaw_integration.lab probe z80_slice
```

The command prints the OpenShell sandbox name, the kernel denial for each oracle operation, and the evidence directory. Open `boundary.json` for syscall results or `openshell-probe.log` for OpenShell output. The denial test uses a deliberately readable synthetic file at the oracle path so a missing file cannot pass the test.

Live smoke run `fd0dd21d0562459d` used OpenShell sandbox `resil-p-35b1922f0f` for its boundary audit. The workload received `Permission denied (errno 13)` on read, list, and write. The OpenShell OCSF log recorded an active policy and `transparent_tcp_policy_denied` for the outbound probe. Each live Z80 candidate ran Verilator in its own OpenShell sandbox. All three blocks passed all five trusted ReSil gates for $0.02827.

The wrapper runs these OpenShell commands through the Linux CLI container. It prepares the image label, workload, and policy path automatically:

```text
openshell sandbox create --name NAME --from IMAGE --no-tty --no-auto-providers --timeout 60 --policy /client/policy.yaml --gateway-endpoint http://127.0.0.1:17688 --color never -- /opt/resil-venv/bin/python /lab/runner/workload.py probe z80_slice z80_alu
openshell logs --source sandbox NAME --gateway-endpoint http://127.0.0.1:17688 --color never
openshell sandbox delete NAME --gateway-endpoint http://127.0.0.1:17688 --color never
```

## 90-second demo

1. In an authorized Gateway chat, send `/resil run z80_slice live`. The reply carries the run ID. The same action works via `openclaw gateway call resil.run --params '{"target":"z80_slice","mode":"live"}'`.
2. In a terminal at the ReSil root, stream recorded gate transitions with `python -m openclaw_integration.lab watch <run-id>`. In chat, `/resil status <run-id>` shows the current gate matrix, memory retrieval, boundary audit and ledger spend. A Gateway client can poll `resil.status`.
3. Send `/resil digest <run-id>`. Open the local sign-off and viewer links. The files live under `RESIL_LAB_STATE/runs/<run-id>/` alongside `boundary.json` and passing RTL. For clients without access to host file links, open the files on the Gateway machine.
4. Verify the actual receipt with `python -m openclaw_integration.verify_demo <run-id>`. It checks the Docker read/list denial, successful public reads and candidate writes, retrieved memory, every gate, positive live spend, and both artifacts.

The Gateway queues immediately. The terminal feed streams each recorded transition. Chat shows a snapshot when asked. For recording, run once before filming and keep the completed receipt available. Elapsed verification time depends on Docker, solver, and API latency.

The terminal-only demo uses the same Gateway service:

```powershell
$queued = openclaw gateway call resil.run --params '{"target":"z80_slice","mode":"live"}' --json | ConvertFrom-Json
$runId = [regex]::Match($queued.text, '\[([0-9a-f]{16})\]').Groups[1].Value
if (!$runId) { throw 'Gateway did not return a ReSil run ID' }
python -m openclaw_integration.lab watch $runId
python -m openclaw_integration.verify_demo $runId
python -m openclaw_integration.lab digest $runId
```


## Intake and trust boundary

Put a public PDF, TXT, or Markdown file in `RESIL_LAB_STATE/inbox/`. Enable the optional `resil_intake` tool for the dedicated agent and ask its matching skill to draft a target. The deterministic tool also works directly:

```powershell
python -m openclaw_integration.lab intake example_chip --file example.txt
python -m openclaw_integration.lab intake z84c00_draft --part Z84C00
```

The catalog currently includes Z80 and Z84C00 public documentation. For other parts, stage the manufacturer's datasheet. Pin extraction uses line-oriented tables. Clock/reset, protocol, and timing excerpts retain page provenance and need review. Scanned images require OCR before intake. Draft jobs remain `needs_reference` until an engineer provisions independent vectors, coverage and a trusted verifier adapter.

The OpenShell YAML policy enables hard-required Landlock and grants direct access to public specs and the candidate directory. Paths outside the allowlist are denied. Every oracle directory and its parent are excluded. An empty network policy blocks sandbox egress. The model call runs through the trusted host router, so the sandbox needs no LLM endpoint or provider credentials. The live worker copies each candidate into its writable sandbox output directory, runs Verilator there, then hands that candidate to the trusted grader. Separate network-disabled reference capture produces samples and compiled evidence solely for the grader. Use OpenClaw's per-agent tool restrictions for unrelated agents that have host access. [NVIDIA OpenShell policy schema](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/policies/schema)

## Workflow and scope

SQLite persists the queue, current proposal, gate events, and block outcomes. The worker lock is released if its process dies. On restart, the Gateway service picks up incomplete work and reuses a saved proposal. The first uncheckpointed API call can be billed before a restart. The shared ledger retains its reservation and all retries remain capped. Existing router rules escalate on repeated error hashes. A budget pause requires the operator to review it. `/resil resume <run-id>` requeues it under the original hard caps.

Z80 and ARINC run offline or live. MIL-STD-1553B runs its existing deterministic four-block and integrated-controller benchmark in offline mode. Intake produces public draft artifacts only. OpenClaw's former TaskFlow API was removed. The service and SQLite workflow provide durable execution on supported releases. The viewer renders the gate evidence and memory receipt. [OpenClaw plugin SDK migration](https://docs.openclaw.ai/plugins/sdk-migration/removed-surfaces)
