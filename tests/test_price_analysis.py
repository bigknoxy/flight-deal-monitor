"""Test price analysis utilities."""

from app.utils import (
    calculate_price_drop,
    detect_deal,
    generate_route_id,
    get_route_type,
)


def test_calculate_price_drop():
    """Test price drop calculation."""
    drop = calculate_price_drop(300.0, 500.0)

    assert drop == 40.0


def test_calculate_price_drop_zero_median():
    """Test price drop calculation with zero median."""
    drop = calculate_price_drop(100.0, 0.0)

    assert drop == 0.0


def test_detect_deal_flash_sale():
    """Test flash sale detection (>=50% off, but not mistake fare)."""
    is_deal, deal_type = detect_deal(200.0, 500.0)  # 60% off

    assert is_deal is True
    assert deal_type == "flash_sale"


def test_detect_deal_mistake_fare():
    """Test mistake fare detection."""
    is_deal, deal_type = detect_deal(100.0, 500.0)

    assert is_deal is True
    assert deal_type == "mistake_fare"


def test_detect_deal_not_a_deal():
    """Test non-deal detection."""
    is_deal, deal_type = detect_deal(600.0, 500.0)

    assert is_deal is False
    assert deal_type is None


def test_detect_deal_equal_price():
    """Test equal price detection."""
    is_deal, deal_type = detect_deal(500.0, 500.0)

    assert is_deal is False
    assert deal_type is None


def test_generate_route_id():
    """Test route ID generation."""
    route_id_1 = generate_route_id("MCI", "LHR", "2024-06-01", "BA")
    route_id_2 = generate_route_id("MCI", "LHR", "2024-06-01", "BA")
    route_id_3 = generate_route_id("MCI", "LHR", "2024-06-02", "BA")

    assert route_id_1 == route_id_2
    assert route_id_1 != route_id_3
    assert len(route_id_1) == 16


def test_route_type_non_us_eu_airports():
    """Test that route type doesn't silently default to domestic for non-US/EU airports."""
    # SYD (Sydney, Australia) -> JFK (US) should NOT be domestic (was the bug)
    result = get_route_type("SYD", "JFK")
    assert result != "domestic", f"SYD->JFK should not be domestic, got {result}"

    # CPT (Cape Town, South Africa) -> JFK (US) should not be domestic (was the bug)
    result = get_route_type("CPT", "JFK")
    assert result != "domestic", f"CPT->JFK should not be domestic, got {result}"

    # Test that unknown->unknown also does NOT default to domestic
    result = get_route_type("XXX", "YYY")
    assert result != "domestic", f"XXX->YYY should not be domestic, got {result}"
