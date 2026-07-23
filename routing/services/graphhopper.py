import requests
from django.conf import settings
from django.core.cache import cache

GRAPHHOPPER_BASE = "https://graphhopper.com/api/1"
NOMINATIM_BASE = "https://nominatim.openstreetmap.org/search"
OSRM_BASE = "https://router.project-osrm.org/route/v1/driving"
USER_AGENT = "FuelRouteOptimizer/1.0"


def geocode(query: str) -> tuple[float, float]:
    """Return (lat, lon) for a free-text location query, caching the result."""
    clean_query = "".join(c for c in query.lower().strip() if c.isalnum() or c == "_")
    cache_key = f"geocode_{clean_query}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    key = getattr(settings, "GRAPHHOPPER_API_KEY", "").strip()

    # Try GraphHopper first if key exists
    if key:
        try:
            resp = requests.get(
                f"{GRAPHHOPPER_BASE}/geocode",
                params={"q": query, "limit": 1, "key": key},
                timeout=5,
            )
            resp.raise_for_status()
            data = resp.json()
            hits = data.get("hits")
            if not hits:
                raise ValueError(f"GraphHopper could not geocode '{query}'")
            point = hits[0]["point"]
            coords = (point["lat"], point["lng"])
            cache.set(cache_key, coords, timeout=86400)
            return coords
        except ValueError:
            raise
        except Exception:
            # On 401 Unauthorized or network error, fallback to Nominatim
            pass

    # Fallback to keyless OpenStreetMap Nominatim
    headers = {"User-Agent": USER_AGENT}
    resp = requests.get(
        NOMINATIM_BASE,
        params={"q": query, "format": "json", "limit": 1},
        headers=headers,
        timeout=8,
    )
    resp.raise_for_status()
    data = resp.json()
    if not data or not isinstance(data, list) or len(data) == 0:
        raise ValueError(f"Could not geocode location '{query}'")

    coords = (float(data[0]["lat"]), float(data[0]["lon"]))
    cache.set(cache_key, coords, timeout=86400)
    return coords


def get_route(start: tuple[float, float], finish: tuple[float, float]) -> dict:
    """Return route distance in miles and raw [lon, lat] coordinates."""
    key = getattr(settings, "GRAPHHOPPER_API_KEY", "").strip()

    # Try GraphHopper first if key exists
    if key:
        try:
            resp = requests.get(
                f"{GRAPHHOPPER_BASE}/route",
                params={
                    "point": [f"{start[0]},{start[1]}", f"{finish[0]},{finish[1]}"],
                    "vehicle": "car",
                    "points_encoded": "false",
                    "instructions": "false",
                    "key": key,
                },
                timeout=10,
            )
            resp.raise_for_status()
            path = resp.json()["paths"][0]
            return {
                "distance_miles": path["distance"] / 1609.34,
                "coordinates": path["points"]["coordinates"],
            }
        except Exception:
            # On 401 Unauthorized or network error, fallback to OSRM
            pass

    # Fallback to keyless OSRM Public API
    headers = {"User-Agent": USER_AGENT}
    url = f"{OSRM_BASE}/{start[1]},{start[0]};{finish[1]},{finish[0]}?overview=full&geometries=geojson"
    resp = requests.get(url, headers=headers, timeout=12)
    resp.raise_for_status()
    data = resp.json()
    if not data.get("routes"):
        raise ValueError("Could not calculate route between specified locations")

    route = data["routes"][0]
    return {
        "distance_miles": route["distance"] / 1609.34,
        "coordinates": route["geometry"]["coordinates"],
    }
