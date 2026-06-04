import os
import json
import httpx
from typing import Optional
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

mcp = FastMCP("smart-hotel")

RESERVATION_URL  = os.getenv("RESERVATION_SERVICE_URL",  "http://localhost:5001")
HOUSEKEEPING_URL = os.getenv("HOUSEKEEPING_SERVICE_URL", "http://localhost:5002")
ANALYTICS_URL    = os.getenv("ANALYTICS_SERVICE_URL",    "http://localhost:5003")


async def _call(method: str, url: str, **kwargs) -> str:
    """Make an HTTP call and return the response as a JSON string."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            r = await client.request(method, url, **kwargs)
            try:
                return json.dumps(r.json())
            except Exception:
                return json.dumps({"status_code": r.status_code, "body": r.text})
        except httpx.ConnectError:
            return json.dumps({"error": f"Could not connect to {url}. Is the service running?"})
        except httpx.TimeoutException:
            return json.dumps({"error": f"Request to {url} timed out."})


# ─────────────────────────────────────────────────────────────
# RESERVATION SERVICE  (localhost:5001 / PostgreSQL)
# ─────────────────────────────────────────────────────────────

@mcp.tool()
async def add_room(
    room_number: str,
    floor: int,
    room_type: str,
    price_per_night: float = 100.0,
) -> str:
    """
    Add a new hotel room to the system.
    room_type must be one of: SINGLE, DOUBLE, SUITE.
    Room is created with AVAILABLE status by default.
    """
    return await _call("POST", f"{RESERVATION_URL}/rooms", json={
        "room_number":     room_number,
        "floor":           floor,
        "type":            room_type,
        "price_per_night": price_per_night,
    })


@mcp.tool()
async def list_rooms(status: Optional[str] = None) -> str:
    """
    List all hotel rooms with their current status.
    Optionally filter by status: AVAILABLE, RESERVED, OCCUPIED, or DIRTY.
    """
    params = {"status": status} if status else {}
    return await _call("GET", f"{RESERVATION_URL}/rooms", params=params)


@mcp.tool()
async def create_reservation(
    guest_name: str,
    room_id: int,
    check_in: Optional[str] = None,
    check_out: Optional[str] = None,
) -> str:
    """
    Book a room for a guest. Sets room status to RESERVED and publishes a Kafka event.
    check_in and check_out should be date strings in YYYY-MM-DD format.
    """
    body: dict = {"guest_name": guest_name, "room_id": room_id}
    if check_in:  body["check_in"]  = check_in
    if check_out: body["check_out"] = check_out
    return await _call("POST", f"{RESERVATION_URL}/reservations", json=body)


@mcp.tool()
async def checkin_guest(reservation_id: int) -> str:
    """
    Check in a guest for an existing reservation.
    Sets reservation to CHECKED_IN and room to OCCUPIED. Publishes Kafka event.
    """
    return await _call("PUT", f"{RESERVATION_URL}/reservations/{reservation_id}/checkin")


@mcp.tool()
async def checkout_guest(reservation_id: int) -> str:
    """
    Check out a guest. Sets reservation to CHECKED_OUT and room to DIRTY.
    This triggers the housekeeping workflow via Kafka and updates analytics.
    """
    return await _call("PUT", f"{RESERVATION_URL}/reservations/{reservation_id}/checkout")


@mcp.tool()
async def list_reservations() -> str:
    """List all reservations in the system with their current statuses."""
    return await _call("GET", f"{RESERVATION_URL}/reservations")


@mcp.tool()
async def reservation_service_health() -> str:
    """Check if the reservation service is up and running."""
    return await _call("GET", f"{RESERVATION_URL}/health")


# ─────────────────────────────────────────────────────────────
# HOUSEKEEPING SERVICE  (localhost:5002 / in-memory)
# ─────────────────────────────────────────────────────────────

@mcp.tool()
async def update_room_cleaning_status(
    room_id: str,
    status: str,
    staff_id: Optional[str] = None,
) -> str:
    """
    Update a room's cleaning status and publish a Kafka event to analytics.
    status must be one of: CLEANING, CLEAN, MAINTENANCE, DIRTY.
    staff_id identifies the staff member performing the action.
    """
    body: dict = {"room_id": room_id, "status": status}
    if staff_id: body["staff_id"] = staff_id
    return await _call("POST", f"{HOUSEKEEPING_URL}/housekeeping/update", json=body)


@mcp.tool()
async def get_cleaning_queue() -> str:
    """
    Get all rooms currently needing cleaning (DIRTY status).
    This is the housekeeping staff work queue.
    """
    return await _call("GET", f"{HOUSEKEEPING_URL}/housekeeping/queue")


@mcp.tool()
async def housekeeping_service_health() -> str:
    """Check if the housekeeping service is up and running."""
    return await _call("GET", f"{HOUSEKEEPING_URL}/health")


# ─────────────────────────────────────────────────────────────
# ANALYTICS SERVICE  (localhost:5003 / MongoDB)
# ─────────────────────────────────────────────────────────────

@mcp.tool()
async def get_occupancy() -> str:
    """
    Get the real-time hotel occupancy dashboard.
    Returns occupied %, counts by status (occupied/available/dirty/cleaning/total),
    and an alert flag if occupancy exceeds 90%.
    """
    return await _call("GET", f"{ANALYTICS_URL}/analytics/occupancy")


@mcp.tool()
async def submit_guest_request(
    room_id: str,
    description: str,
    guest_name: Optional[str] = None,
    category: Optional[str] = None,
) -> str:
    """
    Submit a guest service request (e.g. extra towels, room service, maintenance).
    Request is created with PENDING status. category defaults to 'General'.
    """
    body: dict = {"room_id": room_id, "description": description}
    if guest_name: body["guest_name"] = guest_name
    if category:   body["category"]   = category
    return await _call("POST", f"{ANALYTICS_URL}/requests", json=body)


@mcp.tool()
async def get_pending_requests() -> str:
    """
    Get all unresolved guest service requests (PENDING status).
    Used by staff to see the current guest request work queue.
    """
    return await _call("GET", f"{ANALYTICS_URL}/requests/pending")


@mcp.tool()
async def resolve_guest_request(request_id: str) -> str:
    """
    Mark a guest service request as RESOLVED.
    request_id is the MongoDB ObjectId string from the request record.
    """
    return await _call("PUT", f"{ANALYTICS_URL}/requests/{request_id}/resolve")


@mcp.tool()
async def analytics_service_health() -> str:
    """Check if the analytics service is up and running."""
    return await _call("GET", f"{ANALYTICS_URL}/health")


if __name__ == "__main__":
    mcp.run()
