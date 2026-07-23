import csv
import io
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

import requests
from django.core.management.base import BaseCommand

from routing.models import FuelStation

CENSUS_BATCH_URL = "https://geocoding.geo.census.gov/geocoder/locations/addressbatch"
BENCHMARK = "Public_AR_Current"
US_CITIES_CSV_URL = "https://raw.githubusercontent.com/kelvins/US-Cities-Database/main/csv/us_cities.csv"
BULK_CREATE_BATCH = 1000


class Command(BaseCommand):
    help = "Load fuel price CSV and geocode stations using US Cities dataset with Census batch fallback."

    def add_arguments(self, parser):
        parser.add_argument("csv_file", type=str, help="Path to the fuel prices CSV file")

    def handle(self, *args, **options):
        csv_path = options["csv_file"]
        self.stdout.write(f"Reading {csv_path}...")

        city_db = self._load_us_cities_db()
        self.stdout.write(f"Loaded {len(city_db)} cities in reference database.")

        rows = []
        unmatched_city_state = set()

        with open(csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                city = (row.get("City") or "").strip()
                state = (row.get("State") or "").strip()
                rows.append(row)
                if city and state and (city.lower(), state.upper()) not in city_db:
                    unmatched_city_state.add((city, state))

        self.stdout.write(f"Found {len(rows)} rows. {len(unmatched_city_state)} unique city/state pairs need fallback geocoding.")

        # Fallback geocode via Census
        census_lookup = {}
        if unmatched_city_state:
            census_lookup = self._geocode_pairs_census(unmatched_city_state)
            self.stdout.write(f"Census fallback resolved {len(census_lookup)} additional city/state pairs.")

        # Clear existing entries before loading to prevent duplicates
        FuelStation.objects.all().delete()

        stations = []
        skipped = 0
        for row in rows:
            city = (row.get("City") or "").strip()
            state = (row.get("State") or "").strip()
            key = (city.lower(), state.upper())

            coords = city_db.get(key) or census_lookup.get((city, state))
            if not coords:
                skipped += 1
                continue

            try:
                price = Decimal(row.get("Retail Price", "").strip())
            except (InvalidOperation, AttributeError):
                skipped += 1
                continue

            stations.append(
                FuelStation(
                    opis_id=int(row.get("OPIS Truckstop ID", 0) or 0),
                    name=row.get("Truckstop Name", "").strip(),
                    address=row.get("Address", "").strip(),
                    city=city,
                    state=state,
                    rack_id=int(row.get("Rack ID", 0) or 0),
                    retail_price=price,
                    latitude=coords[0],
                    longitude=coords[1],
                )
            )

        self.stdout.write(f"Creating {len(stations)} fuel station records (skipped {skipped})...")
        for i in range(0, len(stations), BULK_CREATE_BATCH):
            batch = stations[i : i + BULK_CREATE_BATCH]
            FuelStation.objects.bulk_create(batch, batch_size=BULK_CREATE_BATCH)
            self.stdout.write(f"  Created {min(i + BULK_CREATE_BATCH, len(stations))} / {len(stations)}")

        self.stdout.write(self.style.SUCCESS(f"Done! Successfully loaded {len(stations)} fuel stations."))

    def _load_us_cities_db(self):
        city_db = {}
        try:
            req = urllib.request.urlopen(US_CITIES_CSV_URL, timeout=15)
            reader = csv.DictReader(io.StringIO(req.read().decode("utf-8")))
            for r in reader:
                city = (r.get("CITY") or "").strip().lower()
                state = (r.get("STATE_CODE") or "").strip().upper()
                try:
                    lat = float(r["LATITUDE"])
                    lon = float(r["LONGITUDE"])
                    city_db[(city, state)] = (lat, lon)
                except (ValueError, KeyError, TypeError):
                    continue
        except Exception as exc:
            self.stdout.write(self.style.WARNING(f"Could not download US cities DB online: {exc}"))
        return city_db

    def _geocode_pairs_census(self, city_state_pairs):
        lookup = {}
        pairs = list(city_state_pairs)
        total = len(pairs)
        batch_size = 1000

        for start in range(0, total, batch_size):
            batch = pairs[start : start + batch_size]
            output = io.StringIO()
            writer = csv.writer(output)
            for city, state in batch:
                row_id = urllib.parse.quote(f"{city}|{state}")
                # Using '1 Main St' so Census geocoder matches city/state
                writer.writerow([row_id, "1 Main St", city, state, ""])

            payload = output.getvalue().encode("utf-8")
            try:
                response = requests.post(
                    CENSUS_BATCH_URL,
                    data={"benchmark": BENCHMARK},
                    files={"addressFile": ("addresses.csv", io.BytesIO(payload), "text/csv")},
                    timeout=30,
                )
                if response.status_code == 200:
                    lookup.update(self._parse_census_response(response.text))
            except Exception as exc:
                self.stdout.write(self.style.WARNING(f"Census batch geocode failed: {exc}"))

        return lookup

    def _parse_census_response(self, csv_text):
        lookup = {}
        reader = csv.reader(io.StringIO(csv_text))
        for row in reader:
            if not row or len(row) < 13:
                continue
            row_id, lat_str, lon_str = row[0], row[11], row[12]
            if not lat_str or not lon_str:
                continue
            try:
                lat = float(lat_str)
                lon = float(lon_str)
            except ValueError:
                continue
            decoded = urllib.parse.unquote(row_id)
            if "|" in decoded:
                city, state = decoded.split("|", 1)
                lookup[(city, state)] = (lat, lon)
        return lookup
