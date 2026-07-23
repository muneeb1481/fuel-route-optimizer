from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.services.graphhopper import geocode, get_route
from routing.services.route_optimizer import optimize_route


class RouteView(APIView):
    """POST /api/route/ — plan a route and find cheapest fuel stops."""

    def post(self, request):
        start_query = request.data.get("start")
        finish_query = request.data.get("finish")

        if not start_query or not finish_query:
            return Response(
                {"error": "Both 'start' and 'finish' are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            start_coords = geocode(start_query)
            finish_coords = geocode(finish_query)
            route = get_route(start_coords, finish_coords)
            fuel_stops, total_fuel_cost = optimize_route(route)
        except Exception as exc:
            return Response(
                {"error": str(exc)},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response({
            "distance_miles": round(route["distance_miles"], 1),
            "total_fuel_cost": total_fuel_cost,
            "route_geometry": route["coordinates"],
            "fuel_stops": fuel_stops,
        })
