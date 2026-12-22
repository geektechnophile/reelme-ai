# ADR-001: Isolated Python v1.0 Safety Kernel Process vs. Rust/C++ Migration Path

**Status:** Accepted (Pending Gate 0 Architecture Sign-Off)  
**Date:** December 22, 2026  
**Story:** `S0-T1` | **Requirements:** `BR-07`, `BR-16`, `BR-18`, `BR-24`

## Context
In `drone-reel-me` v1.2, control arbitration, FastAPI gateway, AI planning, and CV inference risked sharing a single Python process (GIL contention, GC pauses, memory corruption, or blocked asyncio loops stalling flight commands). At the same time, rewriting the entire v1.0 digital-twin stack in Rust/C++ on Day 1 would slow Sprint 1–4 validation across a small team.

## Decision
1. **v1.0 (Gates 0–5):** Implement `drone-control-arbiter`, `drone-failsafe-monitor`, and `ManualClamper` in **Python 3.12** running inside a **dedicated, isolated OS process** with:
   - CPU core affinity (`sched_setaffinity`) separated from Vision/LLM/Media/Gateway workers.
   - **Zero ML, LLM, OpenCV, or Web imports** enforced by CI static import-boundary checks (`S1-T1`).
   - Garbage collection paused/controlled during active airborne windows (`gc.disable()` after pre-allocation; bounded ring buffers; Pydantic validation at ingress boundary only, never inside the 50 Hz math loop).
   - Fixed `50 Hz` (`20 ms`) tick loop with monotonic overrun alerting (`p99 jitter <5 ms`, `internal preemption <20 ms`).
   - Independent **PX4 onboard companion-loss failsafe** (`COM_OF_LOSS_T`) plus **physical RF RC kill switch** (`<50 ms`) outside the companion computer.
2. **Rust / C++ Migration Interface (Post-Gate 5 / Pre-Commercial Fleet Certification):** Isolate the hot-loop math behind a narrow, schema-frozen IPC boundary (Unix Domain Socket / shared-memory fixed struct) so the Safety Kernel process can be replaced transparently with a Rust or C++20 binary without changing `gateway`, `agentic-flight-director`, `operator-pwa`, or `flight-skill-library`.

## Consequences
- **Positive:** Fast iteration in Sprints 1–4; deterministic fault isolation (a crashed YOLO/LLM/FastAPI process cannot crash or stall `ControlArbiter`); clean future certification path.
- **Negative / Risk:** Python still carries higher tail-latency risk than real-time C++/Rust if misconfigured; mitigated by OS isolation, GC control, PX4 onboard `COM_OF_LOSS_T`, and objective Gate 1 / Gate 5 jitter assertions (`<5 ms p99`).
- **Alternatives Rejected:** (a) Single-process FastAPI + Arbiter (unacceptable blast radius), (b) Full Rust rewrite pre-Gate 1 (delays risk retirement across simulation and UX).
