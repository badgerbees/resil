"""Assert the durable end-to-end receipt for a completed live run."""

import argparse
import json
from contextlib import closing

from openclaw_integration.lab import GATES, STATE, digest, read_jobs, store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id")
    args = parser.parse_args()
    with closing(store()) as conn:
        job = next(row for row in read_jobs(conn) if row["id"] == args.id)
    assert job["mode"] == "live" and job["status"] == "pass", job["status"]
    assert job["spent"] > 0
    audit = job["boundary"]
    assert audit["policy"] == "NVIDIA OpenShell Landlock"
    for operation in ("read", "list", "write"):
        assert audit[operation]["status"] == "blocked", operation
        assert audit[operation]["errno"] in (1, 13), operation
    assert audit["spec_read"] and audit["candidate_write"]
    assert audit["api_key"] == "missing"
    assert audit["secret_file"]["status"] == "blocked" and audit["secret_file"]["errno"] in (1, 13)
    assert audit["proof"]["result"] == "within_boundary"
    assert audit["network"]["status"] == "blocked"
    output = STATE / "runs" / job["id"]
    native_log = (output / "openshell-probe.log").read_text(encoding="utf-8")
    assert "CONFIG:LOADED" in native_log
    assert "transparent_tcp_policy_denied" in native_log
    fence = json.loads((output / "broker-fence.json").read_text(encoding="utf-8"))
    assert fence["binary_fence"] == fence["path_fence"] == "blocked"
    broker_log = (output / "broker-fence.log").read_text(encoding="utf-8")
    assert "DENIED /usr/bin/curl(" in broker_log and "DENIED GET https://api.openai.com/v1/models" in broker_log
    calls = [json.loads(path.read_text(encoding="utf-8")) for path in output.glob("model-*.json")]
    assert len(calls) >= 2 * len(job["blocks"])
    assert {call["operation"] for call in calls} == {"responses", "responses/input_tokens"}
    assert all(call["placeholder_only"] and call["broker"] == "openshell_provider" for call in calls)
    for name, row in job["blocks"].items():
        assert tuple(gate for gate, state in row["gates"].items() if state == "pass") == GATES, name
        assert row["memory"], name
        assert (output / row["openshell_build"]["log"]).is_file(), name
        assert row["openshell_build"]["lint_exit"] == 0, name
        assert row["openshell_build"]["api_key"] == "missing", name
        history = [event for event in job["events"] if event["block"] == name]
        assert set(GATES) <= {gate for event in history for gate, value in event["changes"].items() if value == "pass"}
    if job["target"] == "z80_slice":
        assert any("multidimensional packed declaration" in line for line in job["blocks"]["z80_regs"]["memory"])
    digest(job, output)
    assert json.loads((output / "boundary.json").read_text(encoding="utf-8")) == audit
    assert all((output / artifact).stat().st_size > 0
               for artifact in ("viewer.html", "signoff.md", "openshell-probe.log"))
    print(f"Verified live run {args.id}, {len(job['blocks'])} blocks at 5/5, API spend ${job['spent']:.5f}")


if __name__ == "__main__":
    main()
