"""Host-side telemetry for ReSil runs and their sequential model and tool calls."""

import json
import os
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from time import perf_counter, time


_run = ContextVar("resil_trace_run", default=None)
_last_model_end = ContextVar("resil_last_model_end", default=0.0)
TOOLS = {
    "lint": "Verilator lint",
    "simulation": "Verilator cocotb simulation",
    "coverage": "Verilator coverage",
    "formal": "SymbiYosys + Z3 formal verification",
    "synthesis": "Yosys iCE40 synthesis",
}


def active():
    return _run.get() is not None


def _span(sdk, operation, name, run_id, *, data, **options):
    return sdk.start_span(
        name=f"{operation} {name}",
        attributes={
            "sentry.op": f"gen_ai.{operation}",
            "gen_ai.operation.name": operation,
            "gen_ai.agent.name": "resil",
            "gen_ai.conversation.id": run_id,
            **data,
        },
        **options,
    )


def _messages(role, content):
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": content}]}])


def failure(span, error_type):
    if span is not None:
        span.status = "error"
        span.set_attribute("error.type", error_type)


@contextmanager
def agent(run_id, target, mode):
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        yield None
        return
    try:
        import sentry_sdk
    except ModuleNotFoundError as error:
        if error.name != "sentry_sdk":
            raise
        raise RuntimeError("SENTRY_DSN is set. Install the optional SDK with "
                           "python -m pip install -r requirements-sentry.txt.") from None

    if not sentry_sdk.is_initialized():
        sentry_sdk.init(
            dsn=dsn,
            traces_sample_rate=1.0,
            data_collection={"gen_ai": {"inputs": True, "outputs": True}},
            default_integrations=False,
            auto_enabling_integrations=False,
        )
    token = _run.set((sentry_sdk, run_id, mode))
    timing_token = _last_model_end.set(0.0)
    try:
        with sentry_sdk.new_scope() as scope:
            # A standalone job starts a trace even if this process ran an earlier job.
            if sentry_sdk.get_current_span() is None:
                scope.set_new_propagation_context()
            with _span(sentry_sdk, "invoke_agent", "resil", run_id, data={
                "resil.target": target,
                "resil.mode": mode,
                "gen_ai.input.messages": _messages("user", f"Reconstruct and verify {target} ({mode})."),
            }) as span:
                try:
                    yield span
                except BaseException as error:
                    failure(span, type(error).__name__)
                    raise
    finally:
        _last_model_end.reset(timing_token)
        _run.reset(token)
        sentry_sdk.flush(timeout=10)


def finish_run(span, status, cost):
    if span is not None:
        span.set_attribute("resil.result", status)
        span.set_attribute("resil.cost_usd", cost)
        span.set_attribute("gen_ai.output.messages", _messages("assistant", f"Verification result: {status}."))
        if status != "pass":
            failure(span, status)


@contextmanager
def model_call(request, block, *, attempt, token_count=False, brokered=False):
    run = _run.get()
    if run is None:
        yield None
        return
    sdk, run_id, mode = run
    model = request["model"]
    operation = "count_input_tokens" if token_count else "responses"
    data = {
        "gen_ai.provider.name": "scripted" if mode == "scripted_demo" else "openai",
        "gen_ai.request.model": model,
        "resil.block": block,
        "resil.attempt": attempt,
        "resil.model_operation": operation,
        "resil.brokered": brokered,
    }
    if token_count:
        # The prompt is captured once, on the generation span.
        data["gen_ai.cost.total_tokens"] = 0.0
    else:
        prefix, user = request["input"]
        data.update({
            "gen_ai.system_instructions": prefix["content"],
            "gen_ai.input.messages": _messages("user", user["content"]),
            "gen_ai.request.max_tokens": request["max_output_tokens"],
        })
    with _span(sdk, "chat", model, run_id, data=data, start_timestamp=time()) as span:
        start = perf_counter()
        try:
            yield span
        except BaseException as error:
            failure(span, type(error).__name__)
            raise
        finally:
            span.set_attribute("resil.latency_ms", (perf_counter() - start) * 1_000)
            end = time()
            span.end(end_timestamp=end)
            _last_model_end.set(end)


def model_result(span, response, *, input_tokens, output_tokens, cached, written, cost, text):
    if span is None:
        return
    for key, value in {
        "gen_ai.response.id": response.get("id"),
        "gen_ai.response.model": response.get("model"),
        "gen_ai.usage.input_tokens": input_tokens,
        "gen_ai.usage.output_tokens": output_tokens,
        "gen_ai.usage.total_tokens": input_tokens + output_tokens,
        "gen_ai.usage.cache_read.input_tokens": cached,
        "gen_ai.usage.cache_creation.input_tokens": written,
        "gen_ai.usage.reasoning.output_tokens": (response.get("usage", {}).get("output_tokens_details") or {}).get(
            "reasoning_tokens"
        ),
        "gen_ai.cost.total_tokens": cost if _run.get()[2] != "scripted_demo" else 0.0,
        "gen_ai.output.messages": _messages("assistant", text) if text else None,
    }.items():
        if value is not None:
            span.set_attribute(key, value)


def gate_spans(block, attempt=None):
    return _GateSpans(block, attempt) if active() else nullcontext(lambda event: None)


class _GateSpans:
    """Translate the trusted verifier's ordered gate events into sibling spans."""

    def __init__(self, block, attempt):
        self.block = block
        self.attempt = attempt
        self.gate = None
        self.span = None

    def __enter__(self):
        return self.observe

    def __exit__(self, exc_type, error, traceback):
        if self.span is not None:
            failure(self.span, exc_type.__name__ if exc_type else "gate_result_missing")
            self.span.end()

    def observe(self, event):
        gates = event["gates"]
        now = time()
        # Docker and the host can differ slightly in wall clock time.
        timestamp = max(_last_model_end.get(), min(event.get("timestamp", now), now))
        if self.span is not None:
            result = gates[self.gate]
            if result in ("pending", "skipped", "running"):
                return
            self.span.set_attribute("resil.gate.result", result)
            if result in ("fail", "error"):
                failure(self.span, f"{self.gate}_{result}")
            self.span.end(end_timestamp=timestamp)
            self.gate = self.span = None
        if any(status in ("fail", "error") for status in gates.values()):
            return
        self.gate = next((name for name in TOOLS if gates.get(name) in ("skipped", "running")), None)
        if self.gate is not None:
            sdk, run_id, _ = _run.get()
            name = TOOLS[self.gate]
            attributes = {"gen_ai.tool.name": name, "resil.block": self.block, "resil.gate": self.gate}
            if self.attempt is not None:
                attributes["resil.attempt"] = self.attempt
            self.span = _span(sdk, "execute_tool", name, run_id, data=attributes,
                              start_timestamp=timestamp, active=False)
