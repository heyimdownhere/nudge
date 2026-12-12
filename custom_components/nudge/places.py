"""Auto zones: find a place on OpenStreetMap near home, or save where the person is.

When a reminder names a place with no zone ("when I get to Costco"), Nudge searches
OpenStreetMap (Nominatim, free) inside a box around home, picks the closest match
and asks on the phone: "Use it?" / "I'm here now". Either button creates a normal
Home Assistant zone, which can be moved or deleted later in Settings -> Zones.
Nominatim's usage policy: at most one request a second and an identifying
User-Agent; Nudge sends one search per new place and caches the result.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from dataclasses import asdict, dataclass
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.location import distance

_LOGGER = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "Nudge-HomeAssistant (+https://github.com/heyimdownhere/nudge)"
_rate_lock = asyncio.Lock()
_last_call = 0.0


@dataclass(frozen=True)
class Found:
    name: str  # what OpenStreetMap calls it, e.g. "Costco Wholesale"
    label: str  # name + street + town, for the notification
    latitude: float
    longitude: float
    distance_m: float  # from home

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def map_url(self) -> str:
        """Opens the Google Maps app on a phone that has it, a browser otherwise."""
        return f"https://www.google.com/maps/search/?api=1&query={self.latitude:.6f},{self.longitude:.6f}"


def miles(meters: float) -> str:
    mi = meters / 1609.344
    return f"{mi:.1f} mi" if mi >= 0.1 else f"{meters:.0f} m"


def _box(lat: float, lon: float, km: float) -> str:
    """Nominatim viewbox (left,top,right,bottom) around a point."""
    dlat = km / 111.0
    dlon = km / (111.0 * max(math.cos(math.radians(lat)), 0.01))
    return f"{lon - dlon:.5f},{lat + dlat:.5f},{lon + dlon:.5f},{lat - dlat:.5f}"


def _label(hit: dict[str, Any]) -> str:
    parts = [p.strip() for p in hit.get("display_name", "").split(",") if p.strip()]
    name = hit.get("name") or (parts[0] if parts else "")
    rest = [p for p in parts if p != name][:2]  # e.g. house number/street, town
    return ", ".join([name, *rest]) if name else ", ".join(parts[:3])


async def async_find(hass: HomeAssistant, query: str, home_lat: float, home_lon: float, radius_km: float) -> Found | None:
    """The closest OpenStreetMap match for query within radius_km of home, or None."""
    global _last_call
    params = {
        "q": query,
        "format": "jsonv2",
        "limit": "10",
        "viewbox": _box(home_lat, home_lon, radius_km),
        "bounded": "1",
    }
    session = async_get_clientsession(hass)
    async with _rate_lock:  # one request a second, across all Nudge setups
        wait = 1.1 - (time.monotonic() - _last_call)
        if wait > 0:
            await asyncio.sleep(wait)
        _last_call = time.monotonic()
        async with asyncio.timeout(15):
            resp = await session.get(NOMINATIM_URL, params=params, headers={"User-Agent": USER_AGENT})
            resp.raise_for_status()
            hits = await resp.json()
    best: Found | None = None
    for hit in hits or []:
        try:
            lat, lon = float(hit["lat"]), float(hit["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        meters = distance(home_lat, home_lon, lat, lon) or 0.0
        if meters > radius_km * 1000:
            continue
        cand = Found(hit.get("name") or query, _label(hit), lat, lon, meters)
        if best is None or _rank(cand, query) < _rank(best, query):
            best = cand
    return best


def _rank(found: Found, query: str) -> tuple[bool, float]:
    """Exact name first ("Costco" beats a closer "Costco Gasoline"), then nearest."""
    return (found.name.strip().lower() != query.strip().lower(), found.distance_m)


def zone_collection(hass: HomeAssistant) -> Any:
    """Home Assistant's zone list (the one Settings -> Zones edits), or None.

    Up to 2026.11 hass.data["zone"] is that list itself; from 2026.12 it is a
    ZoneData holding it as .storage_collection. Both are handled.
    """
    data = hass.data.get("zone")
    if data is not None and hasattr(data, "storage_collection"):
        return data.storage_collection
    return data


class ZoneError(Exception):
    """A zone couldn't be created; the message says why."""


async def async_create_zone(hass: HomeAssistant, name: str, latitude: float, longitude: float, radius: float) -> str:
    """Create a normal zone and return its name. Raises ZoneError if it can't."""
    collection = zone_collection(hass)
    if collection is None or not hasattr(collection, "async_create_item"):
        found = type(hass.data.get("zone")).__name__
        raise ZoneError(f"Home Assistant's zone list wasn't where Nudge looks (found {found})")
    taken = {s.name.lower() for s in hass.states.async_all("zone")}
    final, n = name, 2
    while final.lower() in taken:  # "Costco" exists elsewhere: "Costco 2"
        final, n = f"{name} {n}", n + 1
    try:
        await collection.async_create_item(
            {"name": final, "latitude": latitude, "longitude": longitude, "radius": radius, "icon": "mdi:map-marker-radius"}
        )
    except Exception as err:
        raise ZoneError(f"Home Assistant refused the zone: {err}") from err
    return final
