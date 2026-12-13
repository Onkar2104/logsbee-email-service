"""Verify which HTTP and transport outcomes enter a benchmark sample."""

import httpx
import pytest

from scripts.performance_benchmark import BenchmarkCase, measure_requests


@pytest.mark.parametrize(
    ("statuses", "successful"),
    [([202, 429, 500, None], 1), ([429, 500, None], 0)],
)
async def test_benchmark_only_samples_expected_successes(
    statuses: list[int | None], successful: int
) -> None:
    responses = iter(statuses)

    def respond(request: httpx.Request) -> httpx.Response:
        result = next(responses)
        if result is None:
            raise httpx.ReadError("simulated disconnect")
        return httpx.Response(result)

    case = BenchmarkCase("send", "burst", "cold", len(statuses), len(statuses), 0, 1, True)
    async with httpx.AsyncClient(
        base_url="http://test", transport=httpx.MockTransport(respond)
    ) as client:
        result = await measure_requests(client, case, [])

    assert result["valid"] is False
    assert result["outcomes"] == {
        **({"202": successful} if successful else {}),
        "429": 1,
        "500": 1,
        "ReadError": 1,
    }
    assert result["transport_failures"] == {"ReadError:before_transport:no_new_tcp": 1}
    latency = result["successful_latency"]
    assert isinstance(latency, dict)
    assert latency["count"] == successful
    assert ("p95_ms" in latency) is bool(successful)
