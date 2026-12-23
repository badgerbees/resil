# OpenClaw ReSil Lab

This standalone OpenClaw plugin queues ReSil work, starts its worker as a Gateway service, and reports the results from the existing deterministic verifier. The package leaves both the OpenClaw checkout and ReSil's grading and routing code untouched.

## Setup

Use a supported, security-patched Node release, an OpenClaw distribution with plugin services, Python 3.11+, and Docker Desktop in Linux-container mode on x86-64. The lab uses the existing `resil:phase1` image. NVIDIA OpenShell runs the blind candidate build and the separate, provider-attached model request. The existing trusted ReSil grader issues all five gate verdicts with networking disabled.

From the ReSil repository root in PowerShell:

```powershell
docker image inspect resil:phase1
& ./openclaw_integration/sandbox/setup_openshell.ps1
docker compose -f openclaw_integration/sandbox/openshell.compose.yaml logs gateway
# After the Gateway reports "Gateway listener bound":
python -m openclaw_integration.lab prepare-broker
python -m openclaw_integration.lab prove-policy
python -m pip install -r openclaw_integration/requirements.txt
$env:RESIL_LAB_STATE = Join-Path $PWD.Path 'openclaw_integration/.state'
openclaw plugins install --link (Resolve-Path openclaw_integration).Path
openclaw plugins enable resil-lab
openclaw config set plugins.entries.resil-lab.config.repo $PWD.Path
openclaw config set plugins.entries.resil-lab.config.state $env:RESIL_LAB_STATE
openclaw plugins inspect resil-lab --runtime --json
openclaw gateway run
```

Wait for the OpenShell logs to show `Gateway listener bound` on port 17688. The installer checksum-verifies the official Linux CLI and the separately published `openshell-prover` archive, both at 0.1.12. It runs matching OpenShell Gateway, supervisor, and sandbox images through Docker Desktop. The local OpenShell control plane listens on loopback and is for a trusted single-user machine. The Gateway service has the Docker socket. Individual sandbox workloads have no Docker socket or host repository mount. [NVIDIA OpenShell container deployment](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/gateways/container-deployment)

The OpenClaw Gateway process needs access to Docker and Python. For an existing background service, set the plugin config keys `repo`, `state`, and optionally `python` to absolute paths. Restart the Gateway after installing. Use a dedicated lab agent with only the optional `resil_intake` tool enabled for intake. The proposal worker calls the shared ReSil router with public contracts and curated memory. It never delegates proposal generation to a general-purpose agent with host tools.

## 30-second OpenShell policy demo

Run once after the Gateway listener is ready. Warm the images before recording.

```powershell
python -m openclaw_integration.lab probe z80_slice
```

The command prints the OpenShell sandbox name, the oracle and secret-file denials, the absence of API keys and provider handles, the native egress denial, and the effective-policy proof. The files `boundary.json`, `openshell-probe.log`, `effective-cleanroom.yaml`, and `openshell-proof.json` hold the receipt. The denial tests use deliberately readable synthetic files so missing files cannot pass the test.

The warm demo took 10.4 seconds. Its output included:

```text
oracle list: Permission denied (errno 13)
oracle read: Permission denied (errno 13)
oracle write: Permission denied (errno 13)
API key and provider handle: missing
Secret file: Permission denied (errno 13)
openshell-prover: within_boundary (filesystem, network_l4, network_rest, process, landlock)
```

The native OCSF event reported `transparent_tcp_policy_denied` for the candidate's Python socket. Live run `58d98987e35f46cf` passed all five gates on all three Z80 blocks for $0.03065. The run recorded the broker rejecting ordinary curl on the approved host and rejecting `GET /v1/models` from the approved executable.

The wrapper runs these OpenShell commands through the Linux CLI container. It prepares the image label, workload, and policy path automatically:

```text
openshell sandbox create --name NAME --from IMAGE --no-tty --no-auto-providers --timeout 60 --policy /policy/resil_cleanroom_policy.yaml --gateway-endpoint http://127.0.0.1:17688 --color never -- /opt/resil-venv/bin/python /lab/runner/workload.py probe z80_slice z80_alu
openshell sandbox get NAME --policy-only --gateway-endpoint http://127.0.0.1:17688
openshell-prover check effective-cleanroom.yaml --boundary cleanroom_boundary.yaml --output json
openshell logs --source sandbox NAME --gateway-endpoint http://127.0.0.1:17688 --color never
openshell sandbox delete NAME --gateway-endpoint http://127.0.0.1:17688 --color never
```

## Sentry Agent Tracing

Install the host dependencies from the ReSil checkout. With Docker and the OpenShell
gateway running and the OpenAI broker already configured, run:

```powershell
python -m pip install -r requirements.txt -r openclaw_integration/requirements.txt
$env:SENTRY_DSN = Read-Host 'Sentry DSN'
$env:SENTRY_ENVIRONMENT = 'resil-demo'
$env:RESIL_LAB_STATE = Join-Path $env:TEMP ('resil-sentry-' + [guid]::NewGuid().ToString('N'))
python -m openclaw_integration.lab run z80_slice live
python -m openclaw_integration.lab worker
python -m openclaw_integration.lab status
```

The worker flushes its spans before exit. In Sentry, select the project and
`resil-demo` environment, then open the Agents Dashboard or AI Spans and
look for `invoke_agent resil`. The ReSil run ID is the Sentry conversation ID.
Use `offline` in place of `live` to see the agent and tool spans without making
model calls. For OpenClaw chat runs, export the same Sentry variables in the host
Gateway process before launching it. The existing lab state path in the Gateway
plugin settings supplies the run state.

Tracing is opt-in through `SENTRY_DSN`. With a DSN configured, Sentry receives the
public prompt, repair context and generated model text. Oracle source, reference
bundles, provider credentials and raw tool artifacts stay outside the trace.
Candidate and verifier containers keep their existing network restrictions.
[Sentry manual instrumentation](https://docs.sentry.io/platforms/python/agent-tracing/manual-instrumentation/)

## 90-second demo

1. In an authorized Gateway chat, send `/resil run z80_slice live`. The reply carries the run ID. The same action works via `openclaw gateway call resil.run --params '{"target":"z80_slice","mode":"live"}'`.
2. In a terminal at the ReSil root, stream recorded gate transitions with `python -m openclaw_integration.lab watch <run-id>`. In chat, `/resil status <run-id>` shows the current gate matrix, memory retrieval, boundary audit and ledger spend. A Gateway client can poll `resil.status`.
3. Send `/resil digest <run-id>`. Open the local sign-off and viewer links. The files live under `RESIL_LAB_STATE/runs/<run-id>/` alongside `boundary.json` and passing RTL. For clients without access to host file links, open the files on the Gateway machine.
4. Verify the receipt with `python -m openclaw_integration.verify_demo <run-id>`. It checks the native policy proof and denial logs, broker receipts, candidate credential absence, all five gates, API spend, and the output artifacts.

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

The candidate policy enables hard-required Landlock and grants access to public specs and the candidate directory. It excludes oracle and secret paths and allows no egress for any binary. The live worker runs Verilator with that policy and no provider attachment. The separate network-disabled grader consumes the exact candidate and compiled reference evidence. [NVIDIA OpenShell policy schema](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/policies/schema)

The one-time `prepare-broker` command imports an endpointless profile and provisions its provider from the existing host ReSil key over a private stdin pipe. The host router uses a transport that attaches this provider only to short-lived broker sandboxes. OpenShell gives the broker an opaque handle and substitutes the key at the supervisor. The broker policy permits only `/opt/resil-model/transport` to POST to `/v1/responses` or `/v1/responses/input_tokens` on `api.openai.com:443`. The runtime fence checks ordinary curl against that same host and the approved executable against a forbidden REST path. An API key is never a candidate environment variable, image input, or CLI argument. [NVIDIA OpenShell provider binding](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/providers/profiles)

The setup command calls `openshell profile import --file /policy/openai_profile.yaml` and `openshell provider create --name resil-openai --type resil-openai --from-existing` in the trusted CLI container. After a host key rotation, run `python -m openclaw_integration.lab prepare-broker --refresh` to update the provider.

`prove-policy` checks the authored candidate policy against the separately maintained `cleanroom_boundary.yaml`. The live probe also checks the policy exported from the actual sandbox. Both require `within_boundary` and coverage of filesystem, L4, REST, process identity and Landlock. The prover checks policy permissions within its model. The environment and credential-handling checks use runtime receipts. [NVIDIA OpenShell policy prover](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/policies/prover)

## Workflow and scope

SQLite persists the queue, current proposal, gate events, and block outcomes. The worker lock is released if its process dies. On restart, the Gateway service picks up incomplete work and reuses a saved proposal. The first uncheckpointed API call can be billed before a restart. The shared ledger retains its reservation and all retries remain capped. Existing router rules escalate on repeated error hashes. A budget pause requires the operator to review it. `/resil resume <run-id>` requeues it under the original hard caps.

Z80 and ARINC run offline or live. MIL-STD-1553B runs its existing deterministic four-block and integrated-controller benchmark in offline mode. Intake produces public draft artifacts only. OpenClaw's former TaskFlow API was removed. The service and SQLite workflow provide durable execution on supported releases. The viewer renders the gate evidence and memory receipt. [OpenClaw plugin SDK migration](https://docs.openclaw.ai/plugins/sdk-migration/removed-surfaces)
