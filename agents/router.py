"""Route Responses API calls and reserve their maximum cost before submission."""

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import sentry_tracing


NANOS_PER_USD = 1_000_000_000
MAX_COST_PER_PROJECT_USD = 78
MAX_COST_PER_RUN_USD = 5
MAX_COST_PER_SUBBLOCK_USD = 2.50
MAX_RETRIES_PER_SUBBLOCK = 8
UTILITY = "gpt-6-luna"
DEFAULT = "gpt-6.2-sol"
ESCALATION = "gpt-6.3-astra"
# Standard short-context rates in nanodollars per token: input, output,
# cache read, and 30 minute cache write. Requests above 272k are rejected.
RATES = {UTILITY: (100, 500, 10, 125), DEFAULT: (2000, 10000, 100, 2500),
         ESCALATION: (8000, 40000, 400, 10000)}


class BudgetExceededError(RuntimeError):
    pass


class MaxRetriesError(RuntimeError):
    pass


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class Completion:
    text: str
    model: str
    cost_usd: float


class CostLedger:
    def __init__(self, path=None):
        if path is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path) if path is not None else ":memory:", timeout=30)
        self.db.execute("""CREATE TABLE IF NOT EXISTS calls (
            id INTEGER PRIMARY KEY, run TEXT NOT NULL, block TEXT NOT NULL, model TEXT NOT NULL,
            amount INTEGER NOT NULL, settled INTEGER NOT NULL DEFAULT 0)""")
        self.db.commit()

    def close(self):
        self.db.close()

    def reserve(self, run, block, model, maximum):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            caps = (
                ("project", MAX_COST_PER_PROJECT_USD, "1=1", ()),
                ("run", MAX_COST_PER_RUN_USD, "run = ?", (run,)),
                ("sub-block", MAX_COST_PER_SUBBLOCK_USD, "run = ? AND block = ?", (run, block)),
            )
            for scope, cap, where, params in caps:
                used = self.db.execute(f"SELECT COALESCE(SUM(amount), 0) FROM calls WHERE {where}", params).fetchone()[0]
                if used + maximum > int(cap * NANOS_PER_USD):
                    raise BudgetExceededError(f"Request would exceed the ${cap:.2f} {scope} cap")
            return self.db.execute("INSERT INTO calls(run, block, model, amount) VALUES (?, ?, ?, ?)",
                                   (run, block, model, maximum)).lastrowid

    def settle(self, request_id, amount):
        with self.db:
            self.db.execute("UPDATE calls SET amount = ?, settled = 1 WHERE id = ?", (amount, request_id))

    def run_total(self, run):
        amount = self.db.execute("SELECT COALESCE(SUM(amount), 0) FROM calls WHERE run = ?", (run,)).fetchone()[0]
        return amount / NANOS_PER_USD


class OpenAITransport:
    def __init__(self, api_key):
        if not api_key or not api_key.strip():
            raise ProviderError("Set OPENAI_API_KEY to enable a live run")
        self.api_key = api_key.strip()

    def _post(self, endpoint, payload):
        request = Request(f"https://api.openai.com/v1/{endpoint}", data=json.dumps(payload).encode(),
                          headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=120) as response:
                return json.load(response)
        except HTTPError as error:
            raise ProviderError(f"OpenAI {endpoint} returned HTTP {error.code}") from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise ProviderError(f"OpenAI {endpoint} did not return a readable response") from None

    def count(self, request):
        return self._post("responses/input_tokens", {"model": request["model"], "input": request["input"]})["input_tokens"]

    def create(self, request):
        return self._post("responses", request)


class Router:
    def __init__(self, transport, ledger, run, subblock):
        self.transport = transport
        self.ledger = ledger
        self.run = run
        self.subblock = subblock
        self.proposals = 0
        self.previous_hash = None
        self.escalate = False

    def plan(self, prefix, task):
        return self._ask(UTILITY, prefix, task, 1024)

    def propose(self, prefix, task):
        if self.proposals >= 1 + MAX_RETRIES_PER_SUBBLOCK:
            raise MaxRetriesError(f"Used the initial proposal and {MAX_RETRIES_PER_SUBBLOCK} retries")
        model = ESCALATION if self.escalate else DEFAULT
        self.proposals += 1
        self.escalate = False
        return self._ask(model, prefix, task, 8_192)

    def record_failure(self, model, error_hash):
        self.escalate = model == DEFAULT and bool(error_hash) and self.previous_hash == error_hash
        self.previous_hash = error_hash if model == DEFAULT else None

    def _ask(self, model, prefix, task, max_output):
        request = {"model": model, "input": [{"role": "developer", "content": prefix},
                                             {"role": "user", "content": task}],
                   "max_output_tokens": max_output, "store": False, "service_tier": "default",
                   "prompt_cache_options": {"mode": "implicit", "ttl": "30m"}}
        brokered = getattr(self.transport, "brokered", False)
        with sentry_tracing.model_call(request, self.subblock, attempt=self.proposals,
                                       token_count=True, brokered=brokered) as span:
            input_tokens = self.transport.count(request)
            if type(input_tokens) is not int or not 0 <= input_tokens <= 272_000:
                raise BudgetExceededError("Request falls outside the priced short-context envelope")
            if span is not None:
                span.set_attribute("resil.estimated_input_tokens", input_tokens)
        price_in, price_out, price_read, price_write = RATES[model]
        cap = input_tokens * price_write + max_output * price_out
        call = self.ledger.reserve(self.run, self.subblock, model, cap)
        # Keep the reservation if transport or usage fails after submission.
        with sentry_tracing.model_call(request, self.subblock, attempt=self.proposals, brokered=brokered) as span:
            response = self.transport.create(request)
            usage = response.get("usage") or {}
            details = usage.get("input_tokens_details") or {}
            total, output = usage.get("input_tokens"), usage.get("output_tokens")
            cached, written = details.get("cached_tokens", 0), details.get("cache_write_tokens", 0)
            if (not all(type(value) is int and value >= 0 for value in (total, output, cached, written))
                    or cached + written > total or total > input_tokens or output > max_output
                    or response.get("service_tier", "default") != "default"
                    or (details.get("cache_write_tokens_details") or {}).get("ttl_12h_tokens", 0)):
                raise ProviderError("Usage falls outside the reserved billing envelope")
            cost = ((total - cached - written) * price_in + cached * price_read
                    + written * price_write + output * price_out)
            self.ledger.settle(call, cost)
            text = ""
            if response.get("status") == "completed":
                text = "".join(content["text"] for item in response.get("output", []) if item.get("type") == "message"
                               for content in item.get("content", []) if content.get("type") == "output_text")
            sentry_tracing.model_result(span, response, input_tokens=total, output_tokens=output, cached=cached,
                                        written=written, cost=cost / NANOS_PER_USD, text=text)
            if response.get("status") != "completed":
                raise ProviderError("Model response did not complete")
            if not text.strip():
                raise ProviderError("Model produced no usable text")
            return Completion(text, model, cost / NANOS_PER_USD)
