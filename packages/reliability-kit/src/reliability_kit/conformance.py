"""Behaviour-contract conformance harness (component C18).

Vendor adapters regress silently: each one is tested against its own mocks, in its own test
file, with its own idea of what "armed" or "connected" means. A conformance harness fixes that
by running **one** case list against **every** implementation, so a new vendor either passes the
same contract as the others or fails the build.

Three details are deliberate, because they are the bugs this class exists to prevent:

* every case gets a **fresh instance** from the factory — a case that passes only because the
  previous case left the adapter connected is not a contract, it is a sequencing accident;
* a failing case does not stop the run, so one report shows every violation at once;
* the report is data (``CaseResult`` list), not a raised exception, so CI can print it and a
  dashboard can trend it.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

TargetT = TypeVar("TargetT")

CheckFn = Callable[[TargetT], None] | Callable[[TargetT], Awaitable[None]]
Factory = Callable[[], TargetT]
AsyncFactory = Callable[[], Awaitable[TargetT]]


@dataclass(frozen=True, slots=True)
class ConformanceCase(Generic[TargetT]):
    """One behaviour of the contract, checked against a single freshly-built target."""

    name: str
    check: CheckFn[TargetT]


@dataclass(frozen=True, slots=True)
class CaseResult:
    name: str
    passed: bool
    detail: str = ""


@dataclass(frozen=True, slots=True)
class ConformanceReport:
    """Result of running every case against one implementation."""

    target_name: str
    results: tuple[CaseResult, ...] = field(default_factory=tuple)

    @property
    def all_passed(self) -> bool:
        return all(result.passed for result in self.results)

    @property
    def failures(self) -> tuple[CaseResult, ...]:
        return tuple(result for result in self.results if not result.passed)

    def summary(self) -> str:
        passed = len(self.results) - len(self.failures)
        head = f"{self.target_name}: {passed}/{len(self.results)} conformance cases passed"
        if self.all_passed:
            return head
        lines = [head]
        lines.extend(f"  FAIL {result.name}: {result.detail}" for result in self.failures)
        return "\n".join(lines)


class ConformanceHarness(Generic[TargetT]):
    """Runs a shared case list against any number of implementations."""

    def __init__(self, cases: Sequence[ConformanceCase[TargetT]]) -> None:
        if not cases:
            raise ValueError("A conformance harness needs at least one case")
        duplicates = {c.name for c in cases if [x.name for x in cases].count(c.name) > 1}
        if duplicates:
            raise ValueError(f"Duplicate conformance case names: {sorted(duplicates)}")
        self._cases = tuple(cases)

    @property
    def case_names(self) -> tuple[str, ...]:
        return tuple(case.name for case in self._cases)

    def run(self, factory: Factory[TargetT], *, target_name: str = "target") -> ConformanceReport:
        """Run every case synchronously, each against a fresh target."""
        results: list[CaseResult] = []
        for case in self._cases:
            try:
                outcome = case.check(factory())
                if inspect.isawaitable(outcome):
                    raise TypeError(
                        f"Case {case.name!r} is async; use run_async instead of run"
                    )
            except Exception as exc:
                results.append(CaseResult(case.name, False, f"{type(exc).__name__}: {exc}"))
            else:
                results.append(CaseResult(case.name, True))
        return ConformanceReport(target_name=target_name, results=tuple(results))

    async def run_async(
        self,
        factory: Factory[TargetT] | AsyncFactory[TargetT],
        *,
        target_name: str = "target",
    ) -> ConformanceReport:
        """Run every case, awaiting async targets and checks; fresh target per case."""
        results: list[CaseResult] = []
        for case in self._cases:
            try:
                built: Any = factory()
                target = await built if inspect.isawaitable(built) else built
                outcome = case.check(target)
                if inspect.isawaitable(outcome):
                    await outcome
            except Exception as exc:
                results.append(CaseResult(case.name, False, f"{type(exc).__name__}: {exc}"))
            else:
                results.append(CaseResult(case.name, True))
        return ConformanceReport(target_name=target_name, results=tuple(results))
