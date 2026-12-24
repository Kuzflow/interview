from collections import defaultdict
from dataclasses import dataclass
from time import monotonic

import config


@dataclass
class Usage:
    calls: int = 0
    inputs: int = 0
    cached: int = 0
    outputs: int = 0
    chunks: int = 0
    usd: float = 0


class UsageTracker:
    def __init__(self):
        self.started = monotonic()
        self.records = defaultdict(Usage)

    def record(self, kind, model, usage, chunks=0):
        row = self.records[(kind, model)]
        row.calls += 1
        inputs = int(usage.get("prompt_tokens") or usage.get("input_tokens")
                     or (usage.get("total_tokens") if kind == "Embedding" else 0) or 0)
        cached = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        outputs = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        row.inputs += inputs
        row.outputs += outputs
        row.cached += cached
        row.chunks += chunks
        rates = config.PRICING[model]
        amount = (inputs - cached) * rates["input"] + cached * rates["cached"]
        amount += outputs * rates["output"]
        row.usd += amount / 1_000_000 / config.CNY_PER_USD

    def elapsed(self):
        return monotonic() - self.started
