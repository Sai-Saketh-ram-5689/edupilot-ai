"""Connect to all six MCP servers and call tools on every server at the same time.

Real MCP: each server is a separate process, reached over stdio through `mcp.ClientSession`
(the same hub the app uses). Only read-only tools are called, so the demo data is not changed
and no LLM is used.

usage: uv run python -m scripts.mcp_smoke
"""

from __future__ import annotations

import asyncio
import time

from backend.mcp_client.hub import CallContext, MCPHub

CTX = CallContext(conversation_id="mcp-smoke", agent="smoke-test")


def show(results) -> None:
    for r in results:
        mark = "OK  " if r.ok else "FAIL"
        print(f"  {mark} {r.server + '.' + r.tool:<45} {r.duration_ms:>5} ms  {r.summary[:110]}")


async def main() -> None:
    t0 = time.perf_counter()
    async with MCPHub() as hub:
        status = hub.status()
        print(f"Connected in {time.perf_counter() - t0:.1f}s:")
        total = 0
        for s in status["servers"]:
            vis = [t["visibility"] for t in s["tools"]]
            total += len(vis)
            print(f"  {s['name']:<13} {s['status']:<10} protocol {s.get('protocol_version', '-')}  "
                  f"{len(vis):>2} tools ({vis.count('agent')} agent, {vis.count('skill-only')} skill-only, "
                  f"{vis.count('host-only')} host-only)")
        print(f"  total: {len(status['servers'])} servers, {total} tools; "
              f"{len(hub.tools(for_agents=True))} visible to agents\n")

        # Wave 1: one or more independent calls on EVERY server, all in flight together.
        wave1 = [
            ("analytics", "filter_students", {"subject": "Physics", "below_pct": 40}),
            ("analytics", "calculate_class_statistics", {"subject": "Physics", "compare_sections": True}),
            ("documents", "list_documents", {"purpose": "content"}),
            ("documents", "retrieve_academic_content", {"query": "power of a lens", "top_k": 3}),
            ("assessment", "list_generated_papers", {}),
            ("evaluation", "list_submission_batches", {}),
            ("coordination", "list_pending_approvals", {}),
            ("learning", "identify_learning_gaps", {"student_ids": ["S0013"], "subject": "Physics"}),
        ]
        t1 = time.perf_counter()
        res1 = await asyncio.gather(*(hub.call(s, t, a, CTX) for s, t, a in wave1))
        print(f"Wave 1: {len(wave1)} calls on 6 servers concurrently, {time.perf_counter() - t1:.2f}s wall time")
        show(res1)

        # Wave 2: the students found by analytics flow into learning and coordination (concurrently).
        students = [s["student_id"] for s in (res1[0].structured or {}).get("data", {}).get("students", [])]
        if not students:
            print("\nNo students below 40% were returned, so wave 2 is skipped.")
            return
        wave2 = [
            ("learning", "identify_learning_gaps", {"student_ids": students, "subject": "Physics"}),
            ("coordination", "find_available_slots", {"student_ids": students, "subject": "Physics"}),
            ("analytics", "analyse_topic_performance", {"subject": "Physics", "student_ids": students}),
        ]
        t2 = time.perf_counter()
        res2 = await asyncio.gather(*(hub.call(s, t, a, CTX) for s, t, a in wave2))
        print(f"\nWave 2: same {len(students)} students -> 3 servers concurrently, {time.perf_counter() - t2:.2f}s")
        show(res2)

        failed = [r for r in res1 + res2 if not r.ok]
        print(f"\n{len(res1) + len(res2) - len(failed)}/{len(res1) + len(res2)} calls succeeded; "
              f"total {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    asyncio.run(main())
