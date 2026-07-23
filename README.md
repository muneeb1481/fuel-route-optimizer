# ⛽ Fuel Route Optimizer

A Django REST API that takes a start and finish location in the USA, returns the
optimal driving route, and identifies the **cheapest fuel stops** along the way —
minimizing total fuel cost for a vehicle with a 500-mile tank range at 10 MPG.

![Python](https://img.shields.io/badge/Python-3.12-blue)
![Django](https://img.shields.io/badge/Django-5.x-green)
![DRF](https://img.shields.io/badge/DRF-3.x-red)
![License](https://img.shields.io/badge/License-MIT-yellow)

---

## 📋 Table of Contents

- [Features](#features)
- [Tech Stack](#tech-stack)
- [Architecture](#architecture)
- [Setup & Installation](#setup--installation)
- [Loading Fuel Price Data](#loading-fuel-price-data)
- [Running the Server](#running-the-server)
- [API Reference](#api-reference)
- [Frontend Demo](#frontend-demo)
- [Running Tests](#running-tests)
- [Design Decisions](#design-decisions)
- [Known Limitations](#known-limitations)

---

## ✨ Features

- **Optimal fuel stop selection** — greedy cheapest-in-range at each refuel point
- **Zero-config keyless mode** — works out-of-the-box using OSRM + Nominatim if no GraphHopper key is provided
- **GraphHopper primary support** — seamlessly uses GraphHopper when an API key is configured
- **Minimal external API calls** — exactly 3 calls per request (2 geocode + 1 route)
- **7,500+ fuel stations** loaded and geocoded offline from CSV using US Cities database
- **Interactive map frontend** — dark-themed cyan-teal dashboard with Leaflet.js
- **Cached geocoding** — repeated city lookups are cached locally
- **Comprehensive test suite** — 25 unit and integration tests

---

## 🛠 Tech Stack

| Layer          | Technology                          |
|----------------|-------------------------------------|
| **Backend**    | Python 3.12, Django 5.x, DRF       |
| **Database**   | SQLite (dev) — Postgres-ready       |
| **Routing**    | OSRM Public Routing API (Keyless Fallback) / GraphHopper API (Primary) |
| **Geocoding**  | OpenStreetMap Nominatim / GraphHopper (runtime), US Cities Database (offline CSV) |
| **Frontend**   | Single HTML page, Leaflet.js (CDN)  |
| **Env Config** | `django-environ` (.env file)        |

---

## 🏗 Architecture

```
POST /api/route/  {"start": "Chicago, IL", "finish": "Denver, CO"}
         │
         ├── 1. geocode(start)  → GraphHopper or Nominatim (call 1)
         ├── 2. geocode(finish) → GraphHopper or Nominatim (call 2)
         ├── 3. get_route()     → GraphHopper or OSRM      (call 3)
         │
         ├── 4. Walk route geometry, identify refuel points (~450 mi intervals)
         ├── 5. At each point → query local DB (bounding-box + Haversine filter)
         ├── 6. Pick cheapest station in range
         └── 7. Sum fuel cost leg-by-leg → return JSON + route geometry
```

**Total external calls per request: 3** (2 geocode + 1 route).

---

## 🚀 Setup & Installation

### Prerequisites

- Python 3.10+ (3.12 recommended)
- **API Key:** Optional! The application runs in **keyless mode** using OSRM & Nominatim by default. If you have a [GraphHopper API key](https://www.graphhopper.com/), add it to `.env`.

### Steps

```bash
# 1. Clone the repository
git clone https://github.com/your-username/fuel-route-optimizer.git
cd fuel-route-optimizer

# 2. Create and activate a virtual environment
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # macOS / Linux

# 3. Install dependencies
pip install --upgrade pip
pip install django djangorestframework requests django-environ django-cors-headers

# 4. Create .env file in project root (Optional: add your GraphHopper key)
echo GRAPHHOPPER_API_KEY=your_key_here > .env

# 5. Run database migrations
python manage.py migrate
```

---

## 📊 Loading Fuel Price Data

The fuel station CSV is geocoded **once, offline** using the US Cities reference dataset with Census Bureau batch fallback — this never runs at request time.

```bash
python manage.py load_fuel_prices fuel-prices-for-be-assessment.csv
```

This command will:
1. Read all ~8,150 rows from the CSV
2. Cross-reference city/state pairs against 29,000+ US city coordinates
3. Populate the `FuelStation` table with lat/lon coordinates (~7,500+ records)

---

## ▶️ Running the Server

```bash
python manage.py runserver
```

- **API endpoint:** `http://localhost:8000/api/route/`
- **Frontend dashboard:** `http://localhost:8000/`

---

## 📡 API Reference

### `POST /api/route/`

Plan a route and find the cheapest fuel stops.

**Request Body:**
```json
{
  "start": "Chicago, IL",
  "finish": "Denver, CO"
}
```

**Success Response (200):**
```json
{
  "distance_miles": 1004.3,
  "total_fuel_cost": 325.83,
  "route_geometry": [[-87.62, 41.87], [-88.1, 41.5], ...],
  "fuel_stops": [
    {
      "name": "KWIK TRIP #796",
      "city": "Tomah",
      "state": "WI",
      "price": 3.287,
      "lat": 43.98,
      "lon": -90.50
    }
  ]
}
```

---

## 🧠 Design Decisions

### Routing & Geocoding Provider Strategy

We support a **dual-provider strategy**:

| Provider Mode | Geocoding | Routing | API Key Required? | Setup Requirement |
|---------------|-----------|---------|-------------------|-------------------|
| **GraphHopper (Primary)** | GraphHopper Geocode API | GraphHopper Route API | Yes | Free API key in `.env` |
| **OSRM + Nominatim (Fallback)** | OpenStreetMap Nominatim | OSRM Driving API | **No** | Zero setup — works out-of-the-box |

If `GRAPHHOPPER_API_KEY` is present and valid, GraphHopper is used. If the key is unconfigured or returns a 401 Unauthorized error, the system automatically falls back to **OSRM + Nominatim** without throwing an error to the user.

### Why offline CSV geocoding?

The ~8,150 fuel stations need lat/lon coordinates. Geocoding them at request time
would add hundreds of API calls. Instead, we geocode **once at setup** using the
US Cities dataset — no API key required and zero impact on request performance.

### Greedy stop selection

At each forced refuel point (~450 miles), we pick the **cheapest station within
an expanding search radius** (10→50 miles). This is a greedy heuristic that is fast, explainable, and ideal for cross-country routes.

---

## 🧪 Running Tests

```bash
python manage.py test routing
```

The test suite covers:
- Haversine distance math
- Bounding-box station queries
- Greedy route optimizer checkpoints
- REST API endpoint validation and response shapes
- GraphHopper and OSRM fallback mechanisms

---

## 📁 Project Structure

```
fuel-route-optimizer/
├── fuel_route_optimizer/       # Django project settings
├── routing/                    # Main Django app
│   ├── management/commands/
│   │   └── load_fuel_prices.py # One-time CSV import + geocode
│   ├── services/
│   │   ├── graphhopper.py      # GraphHopper + OSRM/Nominatim client
│   │   └── route_optimizer.py  # Core routing algorithm
│   ├── models.py               # FuelStation model
│   ├── views.py                # RouteView API endpoint
│   └── tests.py                # Comprehensive test suite
├── frontend/
│   ├── index.html              # Cyan-teal dashboard UI
│   └── index.html.bak          # Backup state
├── fuel-prices-for-be-assessment.csv
└── README.md
```

---

## 📜 License

MIT
