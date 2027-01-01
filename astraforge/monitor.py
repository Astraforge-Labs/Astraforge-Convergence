# SPDX-License-Identifier: AGPL-3.0-only
"""What a running server says about itself: one JSON line for each event, and measures that Prometheus and the
OpenTelemetry Collector can read.

Nothing here may hold a name, an address, a key or any content. A request is named by its route, never by its path.
"""

from __future__ import annotations

import json
import re
import secrets
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

on = False  # JSON lines, only in the server edition
_now: ContextVar[dict | None] = ContextVar("astraforge_trace", default=None)
_write = threading.Lock()
STEPS = (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)
ALLOWED = {
    "route",
    "method",
    "status",
    "seconds",
    "kind",
    "result",
    "attempts",
    "place",
    "error",
    "release",
    "version",
    "count",
    "reference",
}


def begin(header: str = "") -> dict:
    """Starts the trace of a request. A W3C traceparent from a proxy is continued."""
    found = re.fullmatch(r"00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}", header or "")
    state = {
        "trace": found[1] if found and set(found[1]) != {"0"} else secrets.token_hex(16),
        "route": "",
        "started": time.monotonic(),
    }
    _now.set(state)
    return state


def trace() -> str:
    state = _now.get()
    return state["trace"] if state else ""


def set_route(route: str) -> None:
    state = _now.get()
    if state:
        state["route"] = route


def route() -> str:
    """The address that a request matched, without the ids in it."""
    state = _now.get()
    return state["route"] if state else ""


@contextmanager
def within(trace_id: str) -> Iterator[None]:
    """For work that continues a request later, such as a job."""
    mark = _now.set({"trace": trace_id or secrets.token_hex(16), "route": "", "started": time.monotonic()})
    try:
        yield
    finally:
        _now.reset(mark)


def event(name: str, level: str = "info", **fields) -> None:
    unknown = fields.keys() - ALLOWED
    if unknown:
        raise ValueError(f"Not allowed in the log: {sorted(unknown)}")  # a new field needs a look at what it can hold
    if not on:
        return
    line = json.dumps(
        {
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "level": level,
            "event": name,
            "trace_id": trace(),
            **{k: v for k, v in fields.items() if v not in (None, "")},
        }
    )
    with _write:
        print(line, file=sys.stdout, flush=True)


class Measures:
    """Counters and times in memory. Each server counts for itself, and the collector adds them up."""

    def __init__(self):
        self.lock = threading.Lock()
        self.counts: dict[tuple, float] = defaultdict(float)
        self.times: dict[tuple, list] = {}
        self.help: dict[str, str] = {}

    def add(self, name: str, text: str, value: float = 1, **labels) -> None:
        with self.lock:
            self.help[name] = text
            self.counts[(name, tuple(sorted(labels.items())))] += value

    def took(self, name: str, text: str, seconds: float, **labels) -> None:
        with self.lock:
            self.help[name] = text
            found = self.times.setdefault((name, tuple(sorted(labels.items()))), [[0] * len(STEPS), 0, 0.0])
            for i, step in enumerate(STEPS):
                found[0][i] += seconds <= step
            found[1] += 1
            found[2] += seconds

    def text(self, gauges: dict[str, tuple[str, float]]) -> str:
        """The text format of Prometheus."""

        def labels(pairs, more="") -> str:
            quoted = ",".join(
                [f'{k}="{str(v).replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"' for k, v in pairs]
                + ([more] if more else [])
            )
            return "{" + quoted + "}" if quoted else ""

        with self.lock:
            lines, last = [], ""
            for (name, pairs), value in sorted(self.counts.items()):
                if name != last:
                    lines += [f"# HELP {name} {self.help[name]}", f"# TYPE {name} counter"]
                    last = name
                lines.append(f"{name}{labels(pairs)} {value:g}")
            for (name, pairs), (steps, count, total) in sorted(self.times.items()):
                if name != last:
                    lines += [f"# HELP {name} {self.help[name]}", f"# TYPE {name} histogram"]
                    last = name
                for step, n in zip(STEPS, steps):
                    lines.append(name + "_bucket" + labels(pairs, f'le="{step:g}"') + f" {n}")
                lines.append(name + "_bucket" + labels(pairs, 'le="+Inf"') + f" {count}")
                lines += [f"{name}_count{labels(pairs)} {count}", f"{name}_sum{labels(pairs)} {total:.6f}"]
        for name, (text, value) in gauges.items():
            lines += [f"# HELP {name} {text}", f"# TYPE {name} gauge", f"{name} {value:g}"]
        return "\n".join(lines) + "\n"


measures = Measures()
