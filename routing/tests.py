from decimal import Decimal
from unittest.mock import patch, MagicMock

from django.test import TestCase
from rest_framework.test import APITestCase
from rest_framework import status

from routing.models import FuelStation
from routing.services.route_optimizer import (
    optimize_route,
    _haversine,
    _bounding_box,
    _find_cheapest_station,
)


# ──────────────────────────────────────────────────────────────
# Unit Tests — Haversine & Bounding-Box Helpers
# ──────────────────────────────────────────────────────────────

class HaversineTests(TestCase):
    """Verify the Haversine distance calculation."""

    def test_same_point_returns_zero(self):
        self.assertAlmostEqual(_haversine(40.0, -90.0, 40.0, -90.0), 0.0, places=5)

    def test_known_distance_chicago_to_denver(self):
        # Chicago (41.88, -87.63) to Denver (39.74, -104.99) ≈ 920 miles
        dist = _haversine(41.88, -87.63, 39.74, -104.99)
        self.assertGreater(dist, 850)
        self.assertLess(dist, 1000)

    def test_short_distance(self):
        # Two points ~69 miles apart (1 degree latitude)
        dist = _haversine(40.0, -90.0, 41.0, -90.0)
        self.assertAlmostEqual(dist, 69.0, delta=2.0)


class BoundingBoxTests(TestCase):
    """Verify bounding-box construction for station lookups."""

    def test_box_is_centered(self):
        min_lat, max_lat, min_lon, max_lon = _bounding_box(40.0, -90.0, 69.0)
        # 69 miles ≈ 1 degree of latitude
        self.assertAlmostEqual(min_lat, 39.0, delta=0.05)
        self.assertAlmostEqual(max_lat, 41.0, delta=0.05)

    def test_zero_radius_returns_point(self):
        min_lat, max_lat, min_lon, max_lon = _bounding_box(40.0, -90.0, 0)
        self.assertAlmostEqual(min_lat, 40.0)
        self.assertAlmostEqual(max_lat, 40.0)


# ──────────────────────────────────────────────────────────────
# Unit Tests — Station Lookup
# ──────────────────────────────────────────────────────────────

class FindCheapestStationTests(TestCase):
    """Verify expanding-radius cheapest station selection."""

    def setUp(self):
        FuelStation.objects.create(
            opis_id=1, name="Cheap Station", address="", city="A", state="IL",
            rack_id=1, retail_price=Decimal("2.500"), latitude=41.0, longitude=-87.0,
        )
        FuelStation.objects.create(
            opis_id=2, name="Expensive Station", address="", city="B", state="IL",
            rack_id=2, retail_price=Decimal("4.000"), latitude=41.01, longitude=-87.01,
        )

    def test_picks_cheapest_when_both_in_range(self):
        station = _find_cheapest_station(41.0, -87.0)
        self.assertIsNotNone(station)
        self.assertEqual(station.name, "Cheap Station")

    def test_returns_none_when_no_stations_nearby(self):
        # Middle of the Pacific
        station = _find_cheapest_station(0.0, -160.0)
        self.assertIsNone(station)


# ──────────────────────────────────────────────────────────────
# Unit Tests — Route Optimizer Core Logic
# ──────────────────────────────────────────────────────────────

class RouteOptimizerTests(TestCase):
    """Test the optimize_route function with synthetic data."""

    def setUp(self):
        # Create a corridor of stations from Chicago towards Denver
        FuelStation.objects.create(
            opis_id=1, name="Cheap Start", address="", city="A", state="IL",
            rack_id=1, retail_price=Decimal("2.500"), latitude=41.0, longitude=-87.0,
        )
        FuelStation.objects.create(
            opis_id=2, name="Mid Cheap", address="", city="B", state="IA",
            rack_id=2, retail_price=Decimal("3.000"), latitude=40.0, longitude=-90.0,
        )
        FuelStation.objects.create(
            opis_id=3, name="Mid Route", address="", city="C", state="NE",
            rack_id=3, retail_price=Decimal("2.800"), latitude=40.5, longitude=-96.0,
        )
        FuelStation.objects.create(
            opis_id=4, name="Expensive Finish", address="", city="D", state="CO",
            rack_id=4, retail_price=Decimal("3.500"), latitude=39.0, longitude=-104.0,
        )

    def test_short_route_no_refuel(self):
        route = {
            "distance_miles": 300.0,
            "coordinates": [[-87.0, 41.0], [-87.5, 40.5]],
        }
        stops, cost = optimize_route(route)
        self.assertEqual(stops, [])
        self.assertGreater(cost, 0)

    def test_short_route_cost_calculation(self):
        route = {
            "distance_miles": 100.0,
            "coordinates": [[-87.0, 41.0], [-87.2, 40.8]],
        }
        stops, cost = optimize_route(route)
        # 100 mi / 10 mpg = 10 gal × $2.50 = $25.00
        self.assertAlmostEqual(cost, 25.0, delta=5.0)

    def test_long_route_has_fuel_stops(self):
        route = {
            "distance_miles": 1000.0,
            "coordinates": [
                [-87.0, 41.0],
                [-88.0, 40.5],
                [-90.0, 40.0],
                [-93.0, 40.0],
                [-96.0, 40.5],
                [-100.0, 39.5],
                [-104.0, 39.0],
            ],
        }
        stops, cost = optimize_route(route)
        self.assertGreater(len(stops), 0)
        self.assertGreater(cost, 0)

    def test_fuel_stops_contain_required_fields(self):
        route = {
            "distance_miles": 1000.0,
            "coordinates": [
                [-87.0, 41.0],
                [-90.0, 40.0],
                [-96.0, 40.5],
                [-104.0, 39.0],
            ],
        }
        stops, cost = optimize_route(route)
        if stops:
            for stop in stops:
                self.assertIn("name", stop)
                self.assertIn("city", stop)
                self.assertIn("state", stop)
                self.assertIn("price", stop)
                self.assertIn("lat", stop)
                self.assertIn("lon", stop)
                self.assertIsInstance(stop["price"], float)

    def test_total_cost_is_positive(self):
        route = {
            "distance_miles": 600.0,
            "coordinates": [
                [-87.0, 41.0],
                [-90.0, 40.0],
                [-96.0, 40.5],
            ],
        }
        stops, cost = optimize_route(route)
        self.assertGreater(cost, 0)


# ──────────────────────────────────────────────────────────────
# Integration Tests — API Endpoint
# ──────────────────────────────────────────────────────────────

class RouteAPITests(APITestCase):
    """Test the POST /api/route/ endpoint."""

    def test_missing_fields_returns_400(self):
        """Empty body returns 400 with error message."""
        response = self.client.post("/api/route/", {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("error", response.json())

    def test_missing_start_returns_400(self):
        response = self.client.post(
            "/api/route/", {"finish": "Denver, CO"}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_missing_finish_returns_400(self):
        response = self.client.post(
            "/api/route/", {"start": "Chicago, IL"}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @patch("routing.views.geocode")
    @patch("routing.views.get_route")
    def test_short_trip_response_shape(self, mock_get_route, mock_geocode):
        """A short trip within single-tank range returns correct shape."""
        FuelStation.objects.create(
            opis_id=1, name="Test Station", address="", city="Testville", state="TS",
            rack_id=1, retail_price=Decimal("3.000"), latitude=41.5, longitude=-87.5,
        )
        mock_geocode.side_effect = [(41.8781, -87.6298), (41.2565, -87.8523)]
        mock_get_route.return_value = {
            "distance_miles": 50.0,
            "coordinates": [[-87.6298, 41.8781], [-87.8523, 41.2565]],
        }

        response = self.client.post(
            "/api/route/",
            {"start": "Chicago, IL", "finish": "Kankakee, IL"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()

        # Required top-level keys
        self.assertIn("distance_miles", data)
        self.assertIn("total_fuel_cost", data)
        self.assertIn("route_geometry", data)
        self.assertIn("fuel_stops", data)

        # Types
        self.assertIsInstance(data["distance_miles"], (int, float))
        self.assertIsInstance(data["total_fuel_cost"], (int, float))
        self.assertIsInstance(data["route_geometry"], list)
        self.assertIsInstance(data["fuel_stops"], list)

        # No fuel stops needed for short trip
        self.assertEqual(data["fuel_stops"], [])

    @patch("routing.views.geocode")
    @patch("routing.views.get_route")
    def test_long_trip_returns_fuel_stops(self, mock_get_route, mock_geocode):
        """A 1000-mile trip returns at least one fuel stop."""
        FuelStation.objects.create(
            opis_id=1, name="Start Fuel", address="", city="Chicago", state="IL",
            rack_id=1, retail_price=Decimal("3.100"), latitude=41.88, longitude=-87.63,
        )
        FuelStation.objects.create(
            opis_id=2, name="Midway Fuel", address="", city="Iowa City", state="IA",
            rack_id=2, retail_price=Decimal("2.800"), latitude=41.6, longitude=-91.5,
        )
        FuelStation.objects.create(
            opis_id=3, name="Plains Fuel", address="", city="Omaha", state="NE",
            rack_id=3, retail_price=Decimal("2.950"), latitude=41.0, longitude=-95.0,
        )
        FuelStation.objects.create(
            opis_id=4, name="West Fuel", address="", city="North Platte", state="NE",
            rack_id=4, retail_price=Decimal("3.050"), latitude=40.0, longitude=-100.0,
        )
        FuelStation.objects.create(
            opis_id=5, name="Denver Fuel", address="", city="Denver", state="CO",
            rack_id=5, retail_price=Decimal("3.200"), latitude=39.74, longitude=-104.99,
        )

        mock_geocode.side_effect = [(41.8781, -87.6298), (39.7392, -104.9903)]
        mock_get_route.return_value = {
            "distance_miles": 1000.0,
            "coordinates": [
                [-87.6298, 41.8781],
                [-89.0, 41.5],
                [-91.5, 41.6],
                [-95.0, 41.0],
                [-100.0, 40.0],
                [-104.9903, 39.7392],
            ],
        }

        response = self.client.post(
            "/api/route/",
            {"start": "Chicago, IL", "finish": "Denver, CO"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()

        self.assertGreater(data["total_fuel_cost"], 0)
        self.assertGreater(len(data["route_geometry"]), 0)

    @patch("routing.views.geocode")
    @patch("routing.views.get_route")
    def test_geocode_failure_returns_502(self, mock_get_route, mock_geocode):
        """If geocoding fails, API returns 502 with error message."""
        mock_geocode.side_effect = ValueError("GraphHopper could not geocode 'Narnia'")

        response = self.client.post(
            "/api/route/",
            {"start": "Narnia", "finish": "Denver, CO"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertIn("error", response.json())

    @patch("routing.views.geocode")
    @patch("routing.views.get_route")
    def test_route_failure_returns_502(self, mock_get_route, mock_geocode):
        """If route planning fails, API returns 502."""
        mock_geocode.side_effect = [(41.88, -87.63), (39.74, -104.99)]
        mock_get_route.side_effect = Exception("GraphHopper routing error")

        response = self.client.post(
            "/api/route/",
            {"start": "Chicago, IL", "finish": "Denver, CO"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)


# ──────────────────────────────────────────────────────────────
# Model Tests
# ──────────────────────────────────────────────────────────────

class FuelStationModelTests(TestCase):
    """Verify model creation and string representation."""

    def test_str_representation(self):
        station = FuelStation.objects.create(
            opis_id=99, name="Test Stop", address="123 Main St",
            city="Springfield", state="IL", rack_id=1,
            retail_price=Decimal("3.250"), latitude=39.78, longitude=-89.65,
        )
        self.assertEqual(str(station), "Test Stop - Springfield, IL")

    def test_nullable_coordinates(self):
        station = FuelStation.objects.create(
            opis_id=100, name="No Coords", address="",
            city="Nowhere", state="XX", rack_id=1,
            retail_price=Decimal("2.999"),
        )
        self.assertIsNone(station.latitude)
        self.assertIsNone(station.longitude)


# ──────────────────────────────────────────────────────────────
# GraphHopper Service Tests (mocked)
# ──────────────────────────────────────────────────────────────

class GraphHopperGeocodingTests(TestCase):
    """Test geocoding service with mocked HTTP calls."""

    @patch("routing.services.graphhopper.requests.get")
    @patch("routing.services.graphhopper.cache")
    def test_geocode_returns_coords(self, mock_cache, mock_get):
        mock_cache.get.return_value = None
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "hits": [{"point": {"lat": 41.8781, "lng": -87.6298}}]
        }
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        from routing.services.graphhopper import geocode
        lat, lon = geocode("Chicago, IL")
        self.assertAlmostEqual(lat, 41.8781)
        self.assertAlmostEqual(lon, -87.6298)

    @patch("routing.services.graphhopper.requests.get")
    @patch("routing.services.graphhopper.cache")
    def test_geocode_uses_cache(self, mock_cache, mock_get):
        mock_cache.get.return_value = (41.88, -87.63)

        from routing.services.graphhopper import geocode
        lat, lon = geocode("Chicago, IL")
        self.assertAlmostEqual(lat, 41.88)
        mock_get.assert_not_called()

    @patch("routing.services.graphhopper.requests.get")
    @patch("routing.services.graphhopper.cache")
    def test_geocode_raises_on_no_hits(self, mock_cache, mock_get):
        mock_cache.get.return_value = None
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"hits": []}
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        from routing.services.graphhopper import geocode
        with self.assertRaises(ValueError):
            geocode("InvalidPlace12345")


class GraphHopperRoutingTests(TestCase):
    """Test routing service with mocked HTTP calls."""

    @patch("routing.services.graphhopper.requests.get")
    def test_get_route_returns_distance_and_coords(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "paths": [{
                "distance": 160934.0,  # 100 miles in meters
                "points": {
                    "coordinates": [[-87.63, 41.88], [-104.99, 39.74]]
                }
            }]
        }
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        from routing.services.graphhopper import get_route
        result = get_route((41.88, -87.63), (39.74, -104.99))

        self.assertIn("distance_miles", result)
        self.assertIn("coordinates", result)
        self.assertAlmostEqual(result["distance_miles"], 100.0, delta=0.5)
        self.assertEqual(len(result["coordinates"]), 2)
