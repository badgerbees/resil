"""Durable ReSil job runner used by the OpenClaw gateway service."""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4


HERE = Path(__file__).resolve().parent
ROOT = Path(os.getenv("RESIL_REPO", HERE.parent)).resolve()
STATE = Path(os.getenv("RESIL_LAB_STATE", HERE / ".state")).resolve()
sys.path.insert(0, str(ROOT))

import sentry_tracing  # noqa: E402
from openclaw_integration import boundary, broker, intake, memory, openshell, presentation, verify_policy  # noqa: E402
from agents.proposer import candidate_source  # noqa: E402
from agents.router import BudgetExceededError, CostLedger, Router  # noqa: E402
from run_clone import _append_win, _metrics, _rejected, _utc_now  # noqa: E402

GATES = ("lint", "simulation", "coverage", "formal", "synthesis")
TARGETS = {
    "z80_slice": ("z80_alu", "z80_regs", "z80_decoder"),
    "arinc_429": ("arinc429_tx", "arinc429_rx_parity"),
    "mil_std_1553b": ("manchester_codec", "word_framer_parity", "csr_regfile", "bc_rt_fsm", "mil_std_1553b_top"),
}


def database(path):
    STATE.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(STATE / path, timeout=10)


def store():
    conn = database("jobs.sqlite3")
    conn.execute("CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, data TEXT NOT NULL)")
    return conn


def save(conn, job):
    with conn:
        conn.execute("INSERT OR REPLACE INTO jobs VALUES (?, ?)", (job["id"], json.dumps(job)))


def enqueue(conn, target, mode):
    if target not in TARGETS and not (STATE / "drafts" / intake.slug(target) / "spec/ports.json").is_file():
        raise ValueError("Unknown target")
    if target == "mil_std_1553b" and mode == "live":
        raise ValueError("Use offline for the integrated MIL controller. Live adapters are available for Z80 and ARINC.")
    status = "queued" if target in TARGETS else "needs_reference"
    job = {"id": uuid4().hex[:16], "target": target, "mode": mode, "status": status,
           "blocks": {name: {"gates": dict.fromkeys(GATES, "pending"), "status": "queued", "attempts": []}
                      for name in TARGETS.get(target, ())}, "spent": 0}
    save(conn, job)
    return job


def read_jobs(conn):
    return [json.loads(row[0]) for row in conn.execute("SELECT data FROM jobs ORDER BY rowid DESC")]


def public_prompt(target, block, lessons):
    spec = ROOT / "targets" / target / "spec"
    docs = [(spec / name).read_text(encoding="utf-8") for name in ("port_spec.md", "ports.json")]
    return (f"Write one synthesizable SystemVerilog module named {block} for the exact public port contract. "
            "Return only source. Use syntax compatible with Verilator -Wall and Yosys read_verilog -sv.\n\n"
            + "\n\n".join([*docs, *lessons]))


def compare(conn, job, block, candidate=None, bundle=None):
    row = job["blocks"][block]

    def update(message):
        if "gates" in message:
            matrix = message["gates"]
            if not any(value in ("fail", "error") for value in matrix.values()):
                pending = [gate for gate in GATES if matrix[gate] == "skipped"]
                matrix = {**matrix, **dict.fromkeys(pending, "pending")}
                if pending:
                    matrix[pending[0]] = "running"
            changes = {gate: value for gate, value in matrix.items() if row["gates"].get(gate) != value}
            row["gates"] = matrix
            if changes:
                job.setdefault("events", []).append({"block": block, "changes": changes})
            save(conn, job)

    return boundary.grade(ROOT, HERE, job["target"], block, candidate, bundle, update,
                          attempt=len(row["attempts"]) + 1)


def process_block(conn, job, block, ledger, output):
    row = job["blocks"][block]
    row["status"] = "running"
    if "memory" not in row:
        row["memory"] = memory.recall(STATE / "resil-memory", job["target"], block)
    save(conn, job)
    if job["mode"] == "offline":
        grade = compare(conn, job, block)
    else:
        router = Router(broker.Transport(output), ledger, job["id"], block)
        static = public_prompt(job["target"], block, row["memory"])
        for event in row["attempts"]:
            router.proposals += 1
            router.record_failure(event["model"], event["error_hash"])
        with TemporaryDirectory(prefix="resil-lab-worker-") as folder:
            scratch = Path(folder)
            bundle = scratch / "reference.json"
            boundary.capture(ROOT, HERE, job["target"], block, bundle)
            while len(row["attempts"]) < 4:
                previous = row["attempts"][-1] if row["attempts"] else None
                if "proposal" not in row:
                    evidence = "Implement the initial candidate."
                    if previous:
                        prior = previous["grade"]
                        failed = {name: value for name, value in prior["gates"].items()
                                  if value["status"] in ("error", "fail")}
                        evidence = (f"Repair your last candidate:\n{previous['source']}\n"
                                    f"Failing gates: {json.dumps(failed)}\n"
                                    f"{prior.get('trace_diff') or ''}\nError hash: {prior.get('error_hash')}")
                    row["gates"] = dict.fromkeys(GATES, "pending")
                    save(conn, job)
                    completion = router.propose(static, evidence)
                    row["proposal"] = {"text": completion.text, "model": completion.model, "cost": completion.cost_usd}
                    job["spent"] = ledger.run_total(job["id"])
                    save(conn, job)
                proposal = row["proposal"]
                try:
                    source = candidate_source(proposal["text"])
                except ValueError as error:
                    source, grade = None, _rejected(error)
                else:
                    candidate = scratch / f"{block}.sv"
                    log = output / f"{block}-attempt-{len(row['attempts']) + 1}-openshell.log"
                    row["openshell_build"] = openshell.build_candidate(
                        ROOT, job["target"], block, source, candidate, log)
                    save(conn, job)
                    grade = compare(conn, job, block, candidate, bundle)
                score = grade.get("reward")
                best = max((e["grade"]["reward"] for e in row["attempts"] if e["grade"]["reward"] is not None),
                           default=float("-inf"))
                if score is not None and (score > best or passed(grade)):
                    journal = STATE / "winning_traces.jsonl"
                    record = {
                        "timestamp": _utc_now().isoformat(), "run_id": job["id"], "target_name": job["target"],
                        "subblock_name": block, "iteration": len(row["attempts"]), "mode": "live",
                        "model_used": proposal["model"], "cost_usd": proposal["cost"], "repair_sv": source,
                        "failing_sv": previous["source"] if previous else None,
                        "trace_diff": previous["grade"].get("trace_diff") if previous else None,
                        "error_hash": grade.get("error_hash"), "metrics": _metrics(grade),
                    }
                    same_attempt = lambda old: (old["run_id"], old["subblock_name"], old["iteration"]) == (
                        record["run_id"], record["subblock_name"], record["iteration"])
                    if not journal.exists() or not any(same_attempt(json.loads(line))
                                                       for line in journal.read_text(encoding="utf-8").splitlines()):
                        _append_win(ledger, journal, record)
                row["attempts"].append({"model": proposal["model"], "source": source, "grade": grade,
                                        "error_hash": grade.get("error_hash")})
                row.pop("proposal")
                if passed(grade):
                    (output / f"{block}.sv").write_text(source, encoding="utf-8")
                if passed(grade) or grade["gates"]["coverage"]["status"] == "fail":
                    break
                router.record_failure(proposal["model"], grade.get("error_hash"))
                save(conn, job)
            else:
                grade = row["attempts"][-1]["grade"]
    row["status"] = "pass" if passed(grade) else "fail"
    row["gates"] = {name: gate["status"] for name, gate in grade["gates"].items()}
    row["result"] = grade
    save(conn, job)


def passed(grade):
    return all(grade["gates"].get(name, {}).get("status") == "pass" for name in GATES)


def worker(conn):
    with closing(database("worker.sqlite3")) as lock:
        lock.execute("PRAGMA busy_timeout=0")
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if "locked" in str(error):
                return
            raise
        job = next((entry for entry in reversed(read_jobs(conn)) if entry["status"] in ("queued", "running")), None)
        if job is None:
            return
        with sentry_tracing.agent(job["id"], job["target"], job["mode"]) as span:
            run_job(conn, job)
            sentry_tracing.finish_run(span, job["status"], job["spent"])


def run_job(conn, job):
    job["status"] = "running"
    save(conn, job)
    output = STATE / "runs" / job["id"]
    output.mkdir(parents=True, exist_ok=True)
    ledger = CostLedger(ROOT / "logs/api-budget.sqlite3")
    try:
        if not job.get("boundary", {}).get("proof"):
            job["boundary"] = openshell.probe(ROOT, job["target"], output)
            save(conn, job)
        if job["mode"] == "live" and not job.get("broker_verified"):
            broker.request("fence", {}, output / "broker-fence.json")
            job["broker_verified"] = True
            save(conn, job)
        memory.update(ROOT, STATE / "resil-memory")
        for block, row in job["blocks"].items():
            if row["status"] in ("pass", "fail"):
                continue
            process_block(conn, job, block, ledger, output)
        memory.update(ROOT, STATE / "resil-memory")
        job["status"] = "pass" if all(row["status"] == "pass" for row in job["blocks"].values()) else "fail"
    except BudgetExceededError as error:
        job["status"] = "paused_budget"
        job["reason"] = f"{error}. Operator approval is required to revisit the budget. The configured hard caps still apply."
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        job["status"] = "error"
        job["reason"] = str(error)
    finally:
        job["spent"] = ledger.run_total(job["id"])
        ledger.close()
        save(conn, job)
    digest(job, output)


def status(job):
    return presentation.summary(job)


def refresh_cost(job):
    path = ROOT / "logs/api-budget.sqlite3"
    if path.is_file() and job["mode"] == "live":
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as ledger:
            settled, reserved = ledger.execute("""
                SELECT COALESCE(SUM(CASE WHEN settled THEN amount END), 0),
                       COALESCE(SUM(CASE WHEN NOT settled THEN amount END), 0)
                FROM calls WHERE run = ?
            """, (job["id"],)).fetchone()
        job["spent"], job["reserved"] = settled / 1_000_000_000, reserved / 1_000_000_000


def digest(job, output):
    headings = ["Block", *presentation.GATE_NAMES.values(), "FPGA resources"]
    lines = [f"# ReSil Lab run {job['id']}", "", status(job), "", "## Verification by block", "",
             "| " + " | ".join(headings) + " |", "| " + " | ".join(["---"] * len(headings)) + " |"]
    notes = []
    for block, row in job["blocks"].items():
        mapped = row.get("result", {}).get("gates", {}).get("synthesis", {})
        footprint = f"{mapped['luts']} LUT / {mapped['ffs']} FF" if mapped.get("status") == "pass" else "—"
        results = [row["gates"].get(gate, "pending") for gate in GATES]
        lines.append("| " + " | ".join([f"`{block}`", *results, footprint]) + " |")
        if not (row.get("openshell_build") or row.get("memory")):
            continue
        notes += ["", f"### {block}", ""]
        if build := row.get("openshell_build"):
            notes += [f"OpenShell sandbox {build['sandbox']} · Verilator exit {build['lint_exit']}", ""]
        for note in row.get("memory", []):
            notes += ["```text", note.strip(), "```", ""]
    if notes:
        lines += ["", "## Build evidence and retrieved notes", *notes]
    report = "\n".join(lines) + "\n"
    output.mkdir(parents=True, exist_ok=True)
    signoff, viewer = output / "signoff.md", output / "viewer.html"
    signoff.write_text(report, encoding="utf-8")
    viewer.write_text(presentation.viewer(job), encoding="utf-8")
    return status_with_artifacts(job, output)


def status_with_artifacts(job, output):
    text = status(job)
    links = []
    for name, label in (("viewer.html", "Open verification viewer"), ("signoff.md", "Sign-off report")):
        artifact = output / name
        if artifact.is_file():
            links.append(f"[{label}]({artifact.as_uri()})")
    if not links:
        return text
    audit_links = []
    for name, label in (("boundary.json", "Boundary audit"), ("openshell-probe.log", "OpenShell log"),
                        ("openshell-proof.json", "Policy proof"), ("broker-fence.log", "Broker audit")):
        artifact = output / name
        if artifact.is_file():
            audit_links.append(f"[{label}]({artifact.as_uri()})")
    text += "\n\n" + " · ".join(links)
    if audit_links:
        text += "\n\n**Audit evidence**  \n" + " · ".join(audit_links)
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("target")
    run.add_argument("mode", choices=("live", "offline"))
    for name in ("status", "digest", "resume", "watch"):
        p = sub.add_parser(name)
        p.add_argument("id", nargs="?")
    sub.add_parser("worker")
    prepare = sub.add_parser("prepare-broker")
    prepare.add_argument("--refresh", action="store_true")
    sub.add_parser("prove-policy")
    probe = sub.add_parser("probe")
    probe.add_argument("target", choices=TARGETS)
    ing = sub.add_parser("intake")
    ing.add_argument("target")
    ing.add_argument("--part")
    ing.add_argument("--file")
    args = parser.parse_args()
    if args.command == "intake":
        print(intake.draft(STATE, args.target, args.part, args.file))
        return
    if args.command == "prepare-broker":
        from run_clone import _api_key
        print(broker.configure(_api_key, refresh=args.refresh))
        return
    if args.command == "prove-policy":
        print(verify_policy.show(verify_policy.prove()))
        return
    if args.command == "probe":
        output = STATE / "runs" / f"probe-{uuid4().hex[:12]}"
        output.mkdir(parents=True)
        audit = openshell.probe(ROOT, args.target, output)
        print(f"NVIDIA OpenShell sandbox {audit['sandbox']}")
        for operation in ("list", "read", "write"):
            evidence = audit[operation]
            print(f"oracle {operation}: {evidence['message']} (errno {evidence['errno']})")
        print(f"API key and provider handle: {audit['api_key']}")
        print(f"Secret file: {audit['secret_file']['message']} (errno {audit['secret_file']['errno']})")
        print(verify_policy.show(audit["proof"]))
        print("Public spec read and candidate write passed. Outbound network blocked.")
        for line in (output / "openshell-probe.log").read_text(encoding="utf-8").splitlines():
            if "CONFIG:LOADED" in line or "transparent_tcp_policy_denied" in line:
                print(line)
        print(f"Evidence {output}")
        return
    with closing(store()) as conn:
        if args.command == "worker":
            worker(conn)
        elif args.command == "run":
            print(status(enqueue(conn, args.target, args.mode)))
        else:
            job = next((entry for entry in read_jobs(conn) if args.id in (None, entry["id"])), None)
            if job is None:
                print("No matching ReSil run")
            elif args.command == "resume":
                if not args.id or job["status"] != "paused_budget":
                    raise ValueError("Select a paused-budget run ID")
                job["status"] = "queued"
                job.pop("reason", None)
                save(conn, job)
                print("Operator reviewed the pause. Requeued under the original budget caps.")
            elif args.command == "watch":
                from time import sleep
                previous = None
                seen = 0
                while True:
                    job = next(entry for entry in read_jobs(conn) if entry["id"] == job["id"])
                    refresh_cost(job)
                    events = job.get("events", [])
                    for event in events[seen:]:
                        changes = ", ".join(f"{name}={value}" for name, value in event["changes"].items())
                        print(f"{event['block']} {changes}", flush=True)
                    seen = len(events)
                    current = status(job)
                    if current != previous:
                        print(current, flush=True)
                        previous = current
                    if job["status"] not in ("queued", "running"):
                        break
                    sleep(0.5)
            elif args.command == "status" or job["status"] in ("queued", "running", "needs_reference"):
                refresh_cost(job)
                if job["status"] == "pass":
                    print(status_with_artifacts(job, STATE / "runs" / job["id"]))
                else:
                    print(status(job))
            else:
                print(digest(job, STATE / "runs" / job["id"]))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError) as error:
        sys.exit(str(error))
