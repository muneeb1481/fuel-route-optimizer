import math
from decimal import Decimal

from routing.models import FuelStation

MAX_RANGE_MILES = 500
REFUEL_THRESHOLD_MILES = 450
MPG = 10
SEARCH_RADIUS_START_MILES = 10
SEARCH_RADIUS_MAX_MILES = 50
SEARCH_RADIUS_STEP_MILES = 10


def _haversine(lat1, lon1, lat2, lon2):
    """Return distance in miles between two points given in decimal degrees."""
    R = 3958.8  # Earth radius in miles
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def _bounding_box(lat, lon, radius_miles):
    """Return (min_lat, max_lat, min_lon, max_lon) approximating a square around (lat, lon)."""
    # 1 degree latitude ≈ 69 miles
    delta_lat = radius_miles / 69.0
    delta_lon = radius_miles / (69.0 * math.cos(math.radians(lat))) if lat != 0 else radius_miles / 69.0
    return (
        lat - delta_lat,
        lat + delta_lat,
        lon - delta_lon,
        lon + delta_lon,
    )


def _find_cheapest_station(lat, lon):
    """Find the cheapest fuel station within an expanding search radius."""
    radius = SEARCH_RADIUS_START_MILES
    while radius <= SEARCH_RADIUS_MAX_MILES:
        min_lat, max_lat, min_lon, max_lon = _bounding_box(lat, lon, radius)
        candidates = FuelStation.objects.filter(
            latitude__isnull=False,
            longitude__isnull=False,
            latitude__gte=min_lat,
            latitude__lte=max_lat,
            longitude__gte=min_lon,
            longitude__lte=max_lon,
        )
        in_range = [
            station for station in candidates
            if _haversine(lat, lon, station.latitude, station.longitude) <= radius
        ]
        if in_range:
            return min(in_range, key=lambda s: s.retail_price)
        radius += SEARCH_RADIUS_STEP_MILES
    return None


def _average_fuel_price():
    """Fallback average retail price across all geocoded stations."""
    stations = FuelStation.objects.filter(latitude__isnull=False, longitude__isnull=False)
    prices = [s.retail_price for s in stations]
    if not prices:
        return Decimal("3.50")
    return sum(prices, Decimal(0)) / len(prices)


def optimize_route(route):
    """
    Given a GraphHopper route dict, return fuel stops and total estimated cost.

    Route dict contains:
        distance_miles: total driving distance
        coordinates: list of [lon, lat] points along the route
    """
    coordinates = route["coordinates"]
    total_distance = route["distance_miles"]

    if total_distance <= MAX_RANGE_MILES:
        # No refuelling required; use cheapest station near the route start as a proxy for start fuel.
        start_lat, start_lon = coordinates[0][1], coordinates[0][0]
        station = _find_cheapest_station(start_lat, start_lon)
        price = Decimal(station.retail_price) if station else _average_fuel_price()
        gallons = Decimal(total_distance) / Decimal(MPG)
        return [], float((gallons * price).quantize(Decimal("0.01")))

    fuel_stops = []
    total_cost = Decimal(0)

    # Start with a virtual refuel point at the route origin using the cheapest nearby station.
    start_lat, start_lon = coordinates[0][1], coordinates[0][0]
    prev_station = _find_cheapest_station(start_lat, start_lon)
    prev_price = Decimal(prev_station.retail_price) if prev_station else _average_fuel_price()

    accumulated = 0.0
    prev_idx = 0
    prev_price_for_leg = prev_price

    for i in range(1, len(coordinates)):
        prev = coordinates[i - 1]
        curr = coordinates[i]
        segment_miles = _haversine(prev[1], prev[0], curr[1], curr[0])
        accumulated += segment_miles

        if accumulated >= REFUEL_THRESHOLD_MILES:
            station = _find_cheapest_station(curr[1], curr[0])
            if station is None:
                # Widen search dramatically if still nothing.
                station = _find_cheapest_station(curr[1], curr[0])
            if station is None:
                raise RuntimeError(f"No fuel station found near route point {curr[1]}, {curr[0]}")

            price = Decimal(station.retail_price)
            leg_distance = sum(
                _haversine(coordinates[j - 1][1], coordinates[j - 1][0], coordinates[j][1], coordinates[j][0])
                for j in range(prev_idx + 1, i + 1)
            )
            total_cost += Decimal(leg_distance) / Decimal(MPG) * prev_price_for_leg

            fuel_stops.append({
                "name": station.name,
                "city": station.city,
                "state": station.state,
                "price": float(price),
                "lat": station.latitude,
                "lon": station.longitude,
            })

            prev_price_for_leg = price
            prev_idx = i
            accumulated = 0.0

    # Final leg
    if prev_idx < len(coordinates) - 1:
        leg_distance = sum(
            _haversine(coordinates[j - 1][1], coordinates[j - 1][0], coordinates[j][1], coordinates[j][0])
            for j in range(prev_idx + 1, len(coordinates))
        )
    else:
        leg_distance = 0.0
    total_cost += Decimal(leg_distance) / Decimal(MPG) * prev_price_for_leg

    return fuel_stops, float(total_cost.quantize(Decimal("0.01")))
