import json
import unittest
from importlib.util import find_spec
from unittest.mock import patch

if find_spec("sentry_sdk") is None:
    raise unittest.SkipTest("Install requirements-sentry.txt to run the Sentry tests")

import sentry_sdk
from sentry_sdk.transport import Transport

import sentry_tracing as tracing
from agents.router import CostLedger, Router


class RecordingTransport(Transport):
    def __init__(self):
        super().__init__()
        self.spans = []

    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.type == "span":
                self.spans.extend(json.loads(item.get_bytes())["items"])


class StubBroker:
    brokered = True

    def count(self, request):
        return 12

    def create(self, request):
        return {
            "model": request["model"],
            "status": "completed",
            "usage": {"input_tokens": 10, "output_tokens": 4, "input_tokens_details": {"cached_tokens": 2}},
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "module sample; endmodule"}]}],
        }


class SentryTracingTest(unittest.TestCase):
    def test_no_dsn_skips_sdk_initialization(self):
        with patch.dict("os.environ", {"SENTRY_DSN": ""}), patch.object(sentry_sdk, "init") as init:
            with tracing.agent("no-op", "z80_slice", "offline") as span:
                self.assertIsNone(span)
                self.assertFalse(tracing.active())
            init.assert_not_called()

    def test_router_and_gate_failure_emit_ordered_sibling_spans(self):
        transport = RecordingTransport()
        scope = sentry_sdk.get_global_scope()
        previous = scope.get_client()
        self.addCleanup(scope.set_client, previous)
        scope.set_client(None)
        init = sentry_sdk.init
        ledger = CostLedger()
        self.addCleanup(ledger.close)
        run = "z80-tracing-test"
        router = Router(StubBroker(), ledger, run, "z80_alu")
        with patch.dict("os.environ", {"SENTRY_DSN": "http://test@127.0.0.1/1"}), patch.object(
            sentry_sdk, "init", side_effect=lambda **options: init(transport=transport, **options)
        ):
            with tracing.agent(run, "z80_slice", "live") as agent:
                completion = router.propose("Public port contract", "Generate the ALU.")
                states = dict.fromkeys(tracing.TOOLS, "skipped")
                with tracing.gate_spans("z80_alu", 1) as emit:
                    emit({"gates": states})
                    emit({"gates": {**states, "lint": "fail"}})
                tracing.finish_run(agent, "fail", completion.cost_usd)

            with tracing.agent("next-job", "z80_slice", "offline") as next_agent:
                self.assertNotEqual(next_agent.trace_id, agent.trace_id)
                tracing.finish_run(next_agent, "pass", 0.0)

        transport.spans = [s for s in transport.spans
                           if s["attributes"]["gen_ai.conversation.id"]["value"] == run]
        indexed = {s["attributes"]["sentry.op"]["value"]: s for s in transport.spans}
        agent, tool = indexed["gen_ai.invoke_agent"], indexed["gen_ai.execute_tool"]
        chats = [s for s in transport.spans if s["attributes"]["sentry.op"]["value"] == "gen_ai.chat"]
        self.assertEqual(len(transport.spans), 4)
        self.assertEqual(len(chats), 2)
        for child in [*chats, tool]:
            self.assertEqual(child["parent_span_id"], agent["span_id"])
            self.assertEqual(child["trace_id"], agent["trace_id"])
            self.assertEqual(child["attributes"]["gen_ai.conversation.id"]["value"], run)
        call = next(s for s in chats if s["attributes"]["resil.model_operation"]["value"] == "responses")
        data = {key: attribute["value"] for key, attribute in call["attributes"].items()}
        self.assertEqual(data["gen_ai.provider.name"], "openai")
        self.assertTrue(data["resil.brokered"])
        self.assertEqual(data["gen_ai.usage.input_tokens"], 10)
        self.assertEqual(data["gen_ai.usage.output_tokens"], 4)
        self.assertEqual(data["gen_ai.cost.total_tokens"], completion.cost_usd)
        self.assertLessEqual(call["end_timestamp"], tool["start_timestamp"])
        self.assertEqual(tool["status"], "error")
        self.assertEqual(tool["attributes"]["error.type"]["value"], "lint_fail")
