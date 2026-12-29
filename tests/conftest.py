import pytest

from app.models.flight import FlightDeal


@pytest.fixture(autouse=True)
def _unlimited_alert_budget(monkeypatch):
    """The global hourly alert limiter is process-global state; neutralize it
    so sweep tests (which fire many alerts in one pass) stay deterministic."""
    import app.alert_dispatch as ad

    monkeypatch.setattr(ad, "acquire_alert_slot", lambda: True)


@pytest.fixture(autouse=True)
def _reset_auth_rate_limiter():
    """Per-IP auth counters are process-global; isolate them per test."""
    from app.utils import auth_rate_limiter

    auth_rate_limiter.reset_all()
    yield
    auth_rate_limiter.reset_all()


@pytest.fixture
def make_deal():
    def _make_deal(**kwargs):
        defaults = dict(
            route_id="test_route",
            origin="MCI",
            destination="LHR",
            departure_date="2024-06-01",
            airline="BA",
            flight_numbers="BA123",
            original_price_usd=500.0,
            current_price_usd=150.0,
            price_drop_percent=70.0,
            deal_type="mistake_fare",
            booking_url="https://example.com/book",
        )
        defaults.update(kwargs)
        return FlightDeal(**defaults)

    return _make_deal
