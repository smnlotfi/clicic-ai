"""Lightweight async load & concurrency benchmark for Smart Clinic API.

Usage:
    python -m scripts.load_test --base-url http://localhost:8000 --concurrency 20 --requests 100
"""

import argparse
import asyncio
import statistics
import time

import httpx


async def _worker(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    path: str,
    latencies: list[float],
    statuses: dict[int, int],
) -> None:
    async with sem:
        t0 = time.perf_counter()
        try:
            r = await client.get(path)
            statuses[r.status_code] = statuses.get(r.status_code, 0) + 1
        except Exception:
            statuses[0] = statuses.get(0, 0) + 1
        finally:
            latencies.append((time.perf_counter() - t0) * 1000.0)


async def run_benchmark(base_url: str, path: str, concurrency: int, total_requests: int) -> None:
    sem = asyncio.Semaphore(concurrency)
    latencies: list[float] = []
    statuses: dict[int, int] = {}

    t_start = time.perf_counter()
    async with httpx.AsyncClient(base_url=base_url, timeout=15.0) as client:
        await asyncio.gather(
            *(_worker(client, sem, path, latencies, statuses) for _ in range(total_requests))
        )
    elapsed = time.perf_counter() - t_start

    latencies.sort()
    p50 = statistics.median(latencies) if latencies else 0.0
    p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))] if latencies else 0.0
    p99 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.99))] if latencies else 0.0
    rps = total_requests / elapsed if elapsed > 0 else 0.0

    print(f"Target     : {base_url}{path}")
    print(f"Requests   : {total_requests} (concurrency={concurrency})")
    print(f"Duration   : {elapsed:.2f}s | RPS: {rps:.1f}")
    print(f"Latency ms : p50={p50:.1f}  p95={p95:.1f}  p99={p99:.1f}")
    print(f"Statuses   : {statuses}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Smart Clinic API Load Benchmark")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--path", default="/health")
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--requests", type=int, default=100)
    args = parser.parse_args()
    asyncio.run(run_benchmark(args.base_url, args.path, args.concurrency, args.requests))


if __name__ == "__main__":
    main()
