"""Prometheus-compatible metric registry with bounded label cardinality.

The gateway previously hand-concatenated metric strings and could only export a request
total, so three alerts in ``infra/observability/prometheus_alerts.yml`` referenced metrics
that did not exist. This registry adds counters, gauges and histograms with:

* a hard per-family series cap (default 200 real series, plus one ``__other__``
  overflow series) — a caller cannot blow up memory by inventing label values,
* deterministic, name-sorted exposition so golden-file tests are stable,
* thread safety (metrics are mutated from thread-pool and event-loop code paths).
"""

from __future__ import annotations

import math
import threading
from collections import OrderedDict
from typing import Final

DEFAULT_BUCKETS: Final[tuple[float, ...]] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
)
_OVERFLOW: Final[str] = "__other__"
_MAX_LABEL_VALUE_LEN: Final[int] = 64
_DEFAULT_MAX_SERIES: Final[int] = 200


def _escape_label_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _fmt(value: float) -> str:
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.12g}"


class _Family:
    """Shared bookkeeping for one metric family (name/help/type/labels)."""

    __slots__ = ("_bucket_store", "buckets", "help", "label_names", "name", "series", "sums", "type")

    def __init__(
        self,
        name: str,
        help_text: str,
        metric_type: str,
        label_names: tuple[str, ...],
        buckets: tuple[float, ...] = (),
    ) -> None:
        self.name = name
        self.help = help_text
        self.type = metric_type
        self.label_names = label_names
        self.buckets = tuple(sorted(buckets))
        self.series: OrderedDict[tuple[str, ...], float] = OrderedDict()
        # Histogram-only structures: per-series cumulative counts + running sum.
        self.sums: dict[tuple[str, ...], float] = {}
        self._bucket_store: dict[tuple[str, ...], list[int]] = {}

    def series_key(self, labels: dict[str, str], *, max_series: int) -> tuple[str, ...]:
        if set(labels) != set(self.label_names):
            raise ValueError(
                f"metric {self.name!r} expects labels {self.label_names}, "
                f"got {tuple(sorted(labels))}"
            )
        key = tuple(str(labels[name])[:_MAX_LABEL_VALUE_LEN] for name in self.label_names)
        if key in self.series:
            return key
        if len(self.series) >= max_series and self.label_names:
            overflow_key = tuple(_OVERFLOW for _ in self.label_names)
            self.series.setdefault(overflow_key, 0.0)
            return overflow_key
        self.series.setdefault(key, 0.0)
        return key

    def selector(self, key: tuple[str, ...]) -> str:
        return ",".join(
            f'{name}="{_escape_label_value(raw)}"'
            for name, raw in zip(self.label_names, key, strict=True)
        )

    def render_simple(self) -> list[str]:
        out: list[str] = []
        for key, value in self.series.items():
            selector = self.selector(key)
            out.append(f"{self.name}{{{selector}}} {_fmt(value)}" if selector else f"{self.name} {_fmt(value)}")
        return out

    def render_histogram(self) -> list[str]:
        out: list[str] = []
        for key in self.series:
            selector = self.selector(key)
            counts = self._bucket_counts(key)
            running = 0
            for index, bound in enumerate(self.buckets):
                running += counts[index]
                out.append(
                    f"{self.name}_bucket{{{selector},le=\"{_fmt(bound)}\"}} {running}"
                    if selector
                    else f'{self.name}_bucket{{le="{_fmt(bound)}"}} {running}'
                )
            running += counts[-1]
            out.append(
                f'{self.name}_bucket{{{selector},le="+Inf"}} {running}'
                if selector
                else f'{self.name}_bucket{{le="+Inf"}} {running}'
            )
            out.append(
                f"{self.name}_sum{{{selector}}} {_fmt(self.sums.get(key, 0.0))}"
                if selector
                else f"{self.name}_sum {_fmt(self.sums.get(key, 0.0))}"
            )
            out.append(
                f"{self.name}_count{{{selector}}} {running}"
                if selector
                else f"{self.name}_count {running}"
            )
        return out

    def _bucket_counts(self, key: tuple[str, ...]) -> list[int]:
        counts = self._bucket_store.get(key)
        if counts is None:
            counts = [0] * (len(self.buckets) + 1)
            self._bucket_store[key] = counts
        return counts


class Counter:
    """Monotonically increasing counter."""

    __slots__ = ("_family", "_lock", "_max_series")

    def __init__(self, family: _Family, max_series: int, lock: threading.Lock) -> None:
        self._family = family
        self._max_series = max_series
        self._lock = lock

    def inc(self, labels: dict[str, str] | None = None, value: float = 1.0) -> None:
        if value < 0:
            raise ValueError("counters must increase monotonically")
        with self._lock:
            key = self._family.series_key(labels or {}, max_series=self._max_series)
            self._family.series[key] += value

    def set_total(self, value: float, labels: dict[str, str] | None = None) -> None:
        """Mirror an authoritative external counter (e.g. a runtime-owned tally).

        Prometheus only requires monotonicity *between scrapes*; when the tally already
        lives in the domain object, copying it is safer than double-counting increments.
        """
        if value < 0:
            raise ValueError("counters must not be negative")
        with self._lock:
            key = self._family.series_key(labels or {}, max_series=self._max_series)
            self._family.series[key] = float(value)


class Gauge:
    """Instantaneous value that can go up or down."""

    __slots__ = ("_family", "_lock", "_max_series")

    def __init__(self, family: _Family, max_series: int, lock: threading.Lock) -> None:
        self._family = family
        self._max_series = max_series
        self._lock = lock

    def set(self, value: float, labels: dict[str, str] | None = None) -> None:
        with self._lock:
            self._family.series[self._family.series_key(labels or {}, max_series=self._max_series)] = float(value)

    def inc(self, labels: dict[str, str] | None = None, value: float = 1.0) -> None:
        with self._lock:
            self._family.series[self._family.series_key(labels or {}, max_series=self._max_series)] += value

    def dec(self, labels: dict[str, str] | None = None, value: float = 1.0) -> None:
        self.inc(labels, -value)


class Histogram:
    """Cumulative histogram rendered as Prometheus ``_bucket``/``_sum``/``_count``."""

    __slots__ = ("_family", "_lock", "_max_series")

    def __init__(self, family: _Family, max_series: int, lock: threading.Lock) -> None:
        self._family = family
        self._max_series = max_series
        self._lock = lock

    def observe(self, value: float, labels: dict[str, str] | None = None) -> None:
        with self._lock:
            key = self._family.series_key(labels or {}, max_series=self._max_series)
            counts = self._family._bucket_counts(key)
            for index, bound in enumerate(self._family.buckets):
                if value <= bound:
                    counts[index] += 1
                    break
            else:
                counts[-1] += 1
            self._family.sums[key] = self._family.sums.get(key, 0.0) + float(value)

    def count(self, labels: dict[str, str] | None = None) -> int:
        key = tuple(str((labels or {})[name]) for name in self._family.label_names)
        with self._lock:
            return sum(self._family._bucket_counts(key))


class MetricsRegistry:
    """Owns metric families and renders the Prometheus text exposition format."""

    def __init__(self, *, max_series_per_family: int = _DEFAULT_MAX_SERIES) -> None:
        self._max_series = max_series_per_family
        self._families: dict[str, _Family] = {}
        self._lock = threading.Lock()

    def _family(
        self,
        name: str,
        help_text: str,
        metric_type: str,
        labels: tuple[str, ...],
        buckets: tuple[float, ...] = (),
    ) -> _Family:
        with self._lock:
            existing = self._families.get(name)
            if existing is not None:
                if existing.type != metric_type:
                    raise ValueError(f"metric {name!r} already registered as {existing.type}")
                return existing
            family = _Family(name, help_text, metric_type, labels, buckets)
            # Label-less families are exported immediately with a zero sample so alerting
            # rules never see a missing series (a histogram alert would otherwise never fire
            # until the first observation).
            if not labels:
                family.series.setdefault((), 0.0)
            self._families[name] = family
            return family

    def counter(self, name: str, *, help_text: str, labels: tuple[str, ...] = ()) -> Counter:
        return Counter(self._family(name, help_text, "counter", labels), self._max_series, self._lock)

    def gauge(self, name: str, *, help_text: str, labels: tuple[str, ...] = ()) -> Gauge:
        return Gauge(self._family(name, help_text, "gauge", labels), self._max_series, self._lock)

    def histogram(
        self,
        name: str,
        *,
        help_text: str,
        buckets: tuple[float, ...] = DEFAULT_BUCKETS,
        labels: tuple[str, ...] = (),
    ) -> Histogram:
        return Histogram(
            self._family(name, help_text, "histogram", labels, buckets),
            self._max_series,
            self._lock,
        )

    def render(self) -> str:
        """Render every family in stable name order as Prometheus text exposition."""
        lines: list[str] = []
        with self._lock:
            families = [self._families[name] for name in sorted(self._families)]
        for family in families:
            lines.append(f"# HELP {family.name} {family.help}")
            lines.append(f"# TYPE {family.name} {family.type}")
            lines.extend(
                family.render_histogram() if family.type == "histogram" else family.render_simple()
            )
        return "\n".join(lines) + ("\n" if lines else "")

    def reset(self) -> None:
        """Drop all series (test isolation)."""
        with self._lock:
            self._families.clear()


def percentile(values: list[float], quantile: float) -> float:
    """Nearest-rank percentile helper used by the soak harness."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(quantile * len(ordered)) - 1))
    return ordered[index]
