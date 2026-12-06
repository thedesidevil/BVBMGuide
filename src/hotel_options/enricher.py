from __future__ import annotations
import io
import re
import httpx
from PIL import Image

from src.hotel_options.models import HotelRow, EnrichedHotel
from src.common.brand_voice import HOTEL_DESCRIPTION_SYSTEM

# Places API (New). Costs are driven by the field mask, so each call asks for the minimum:
#  - existence check: places.id only (the free "IDs only" tier)
#  - details: only the fields the document uses
_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
_DETAILS_URL = "https://places.googleapis.com/v1/places/{}"
_MEDIA_URL = "https://places.googleapis.com/v1/{}/media"
_DETAILS_MASK = "displayName,formattedAddress,internationalPhoneNumber,rating,userRatingCount,photos"


def _headers(api_key: str, mask: str) -> dict:
    return {"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": mask, "Content-Type": "application/json"}


def _fetch_photo(photo_name: str, max_width: int, api_key: str, timeout: float = 15) -> bytes:
    resp = httpx.get(
        _MEDIA_URL.format(photo_name),
        params={"maxWidthPx": max_width, "key": api_key},
        follow_redirects=True,
        timeout=timeout,
    )
    resp.raise_for_status()
    return _sanitize_photo_bytes(resp.content)
_PLACE_ID_RE = re.compile(r'ChIJ[A-Za-z0-9_\-]+')


def _sanitize_photo_bytes(photo_bytes: bytes) -> bytes:
    """Re-encode a fetched photo through Pillow, stripping EXIF/TIFF metadata.

    Some Google Place photos carry an EXIF segment that python-docx's minimal
    image-header parser can't walk (raises UnexpectedEndOfFileError with no
    message when add_picture() is later called), even though the JPEG itself
    is perfectly valid. Round-tripping through Pillow drops that metadata.
    """
    try:
        img = Image.open(io.BytesIO(photo_bytes))
        fmt = img.format or "JPEG"
        if fmt == "JPEG" and img.mode != "RGB":
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format=fmt)
        return buf.getvalue()
    except Exception:
        return photo_bytes

_DESCRIPTION_PROMPT = """\
Write a hotel description for a client accommodation proposal.

Hotel: {name}
Category: {category}
Address: {address}
Rating: {rating}/5 ({rating_count} reviews)
Cancellation policy: {cancellation}
Meal plan: {meal_type}

Output only the description, nothing else."""


def place_id_from_maps_url(url: str) -> str | None:
    m = _PLACE_ID_RE.search(url)
    return m.group(0) if m else None


def fetch_destination_photo(destination: str, api_key: str) -> bytes | None:
    """Fetch a representative panoramic photo for the destination city."""
    try:
        resp = httpx.post(
            _SEARCH_URL,
            headers=_headers(api_key, "places.photos"),
            json={"textQuery": f"{destination} architecture street", "pageSize": 1},
            timeout=10,
        )
        resp.raise_for_status()
        places = resp.json().get("places", [])
        photos = places[0].get("photos", []) if places else []
        if not photos:
            return None
        return _fetch_photo(photos[0]["name"], 1200, api_key, timeout=10)
    except Exception:
        return None


def check_hotels_exist(
    hotel_names: list[str], destination: str, api_key: str
) -> dict[str, str | None]:
    result: dict[str, str | None] = {}
    for name in hotel_names:
        resp = httpx.post(
            _SEARCH_URL,
            headers=_headers(api_key, "places.id"),
            json={"textQuery": f"{name} {destination}", "pageSize": 1},
            timeout=15,
        )
        resp.raise_for_status()  # a denied key or quota error must raise, never read as "not found"
        hits = resp.json().get("places", [])
        result[name] = hits[0]["id"] if hits else None
    return result


def enrich_hotel(
    hotel: HotelRow,
    place_id: str,
    destination: str,
    api_key: str,
    ai_client,
) -> EnrichedHotel:
    # Place Details (New)
    details_resp = httpx.get(
        _DETAILS_URL.format(place_id),
        headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": _DETAILS_MASK},
        timeout=15,
    )
    details_resp.raise_for_status()
    detail = details_resp.json()

    official_name = (detail.get("displayName") or {}).get("text") or hotel.name
    address = detail.get("formattedAddress", "")
    phone = detail.get("internationalPhoneNumber", "")
    rating = float(detail.get("rating", 0))
    rating_count = int(detail.get("userRatingCount", 0))
    maps_url = f"https://www.google.com/maps/place/?q=place_id:{place_id}"

    # Photo (one only)
    photo_bytes: bytes | None = None
    photos = detail.get("photos", [])
    if photos:
        photo_bytes = _fetch_photo(photos[0]["name"], 800, api_key)

    # AI description
    prompt = _DESCRIPTION_PROMPT.format(
        name=official_name,
        category=hotel.category,
        address=address,
        rating=rating,
        rating_count=rating_count,
        cancellation=hotel.cancellation or "Not specified",
        meal_type=hotel.meal_type or "Not specified",
    )
    description = ai_client.complete(
        prompt,
        max_tokens=300,
        temperature=0.4,
        system=HOTEL_DESCRIPTION_SYSTEM,
    )

    return EnrichedHotel(
        official_name=official_name,
        address=address,
        phone=phone,
        rating=rating,
        rating_count=rating_count,
        maps_url=maps_url,
        photo_bytes=photo_bytes,
        description=description,
        cancellation=hotel.cancellation,
        meal_type=hotel.meal_type,
        category=hotel.category,
        dates=hotel.dates,
        room_type=hotel.room_type,
    )
