from datetime import date

import pytest

from connectonion.core.usage import calculate_gemini4_cost, calculate_cost


@pytest.mark.parametrize("day,reads,writes,expected", [
    (11, 0, 100_000, 0.15),
    (12, 0, 100_000, 0.1875),
    (12, 100_000, 0, 0.0075),
    (12, 60_000, 30_000, 0.07575),
    (12, 0, 0, 0.15),
    (11, 0, None, 0.15),
    (12, 0, None, None),
])
def test_cache_pricing(day, reads, writes, expected):
    result = calculate_gemini4_cost(
        input_tokens=100_000, output_tokens=0,
        cache_read_tokens=reads, cache_write_tokens=writes,
        input_rate=1.50, output_rate=7.50,
        billing_date=date(2027, 1, day),
    )
    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(expected)


@pytest.mark.parametrize("reads,writes", [(-1, 0), (0, -1), (100_001, 0), (60_000, 50_000)])
def test_invalid_cache_counts(reads, writes):
    with pytest.raises(ValueError):
        calculate_gemini4_cost(
            input_tokens=100_000, output_tokens=0,
            cache_read_tokens=reads, cache_write_tokens=writes,
            input_rate=1.50, output_rate=7.50,
            billing_date=date(2027, 1, 12),
        )


def test_output_and_service_tier_rates():
    assert calculate_gemini4_cost(
        input_tokens=100_000, output_tokens=10_000,
        cache_read_tokens=60_000, cache_write_tokens=30_000,
        input_rate=4.0, output_rate=20.0,
        billing_date=date(2027, 1, 12),
    ) == pytest.approx(0.402)


def test_live_estimator_unchanged():
    assert calculate_cost("co/gemini-4-hydrogen", 100_000, 0, 60_000, 30_000) == pytest.approx(0.0645)
    assert calculate_cost("gemini-3.8-flash", 100_000, 0, 60_000) == pytest.approx(0.0345)
