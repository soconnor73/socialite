import html
import json
import re
from typing import List, Dict, Any, Optional
from .base import BaseParser

LISTING_URL = 'https://www.croonersmn.com/wp-json/crooners/eventbrite/v1/listing'

_DAY_RE = re.compile(r'\b(\d{1,2})\b')
_TIME_RE = re.compile(r'^\s*(\d{1,2}):(\d{2})\s*([ap])\.?m\.?\s*$', re.IGNORECASE)


class CroonersSupperClubParser(BaseParser):
    """
    Parser for the Crooners Supper Club events calendar.
    URL: https://www.croonersmn.com/calendar/

    The site no longer runs The Events Calendar (Tribe). Its calendar page is
    now fed by a custom, Eventbrite-backed WordPress REST endpoint:

        /wp-json/crooners/eventbrite/v1/listing        (scope=window, default)

    The default "window" scope returns upcoming events (about four months
    ahead), which covers the scraper's 120-day window in a single request.
    ("full" scope returns every event back to 2018 and is not used.)

    The response is a JSON array:

        [count, <flag>, {room_id: room_name, ...}, [event, ...]]

    and each event looks like:

        {"url": ..., "title": ..., "venue": 13, "month": "2026-12",
         "start": 1796598000, "date": "Dec 6", "time": "5:00 pm",
         "price": "$30.00 - $40.00", "thumb": ...}

    The calendar date is built from ``month`` (YYYY-MM) plus the day number in
    ``date``, both already in the venue's local time, so no timezone
    conversion of the ``start`` Unix timestamp is needed.

    Crooners has several rooms (e.g. Main Stage Showroom, Dunsmore Jazz Room,
    Maggie's Piano Lounge); the room is kept in the venue name.
    """

    def _clean(self, text: str) -> str:
        if not text:
            return ''
        text = html.unescape(str(text))
        text = text.replace('\xa0', ' ').replace('\u2011', '-')
        text = text.replace('\u2018', "'").replace('\u2019', "'")
        text = text.replace('\u201c', '"').replace('\u201d', '"')
        return ' '.join(text.split()).strip()

    def _split_response(self, data) -> tuple:
        """Return (rooms, events) from the listing response."""
        if isinstance(data, list) and len(data) >= 4 and isinstance(data[3], list):
            rooms = data[2] if isinstance(data[2], dict) else {}
            return rooms, data[3]
        if isinstance(data, dict):
            # Tolerate a keyed variant of the same payload.
            rooms = data.get('venues') or {}
            events = data.get('events') or []
            return (rooms if isinstance(rooms, dict) else {}), (events if isinstance(events, list) else [])
        return {}, []

    def _event_date(self, ev: Dict) -> Optional[str]:
        month = str(ev.get('month', ''))
        m = _DAY_RE.search(str(ev.get('date', '')))
        if not re.fullmatch(r'\d{4}-\d{2}', month) or not m:
            return None
        day = int(m.group(1))
        if not 1 <= day <= 31:
            return None
        return f"{month}-{day:02d}"

    def _format_time(self, raw: str) -> str:
        m = _TIME_RE.match(raw or '')
        if not m:
            return self._clean(raw)
        return f"{int(m.group(1))}:{m.group(2)} {m.group(3).upper()}M"

    def _parse_event(self, ev: Dict, rooms: Dict) -> Optional[Dict[str, Any]]:
        if not isinstance(ev, dict):
            return None
        title = self._clean(ev.get('title', ''))
        date = self._event_date(ev)
        if not title or not date:
            return None

        room = self._clean(rooms.get(str(ev.get('venue', '')), ''))
        venue = f"Crooners - {room}" if room else 'Crooners Supper Club'

        time_str = self._format_time(ev.get('time', ''))
        price = self._clean(ev.get('price', ''))
        support_raw = f"{time_str}  {price}".strip()

        return {
            'date': date,
            'end_date': date,
            'venue': venue,
            'title': title,
            'tour': 'Live Music',
            'support_raw': support_raw,
            'artists': [title],
            'link': ev.get('url', ''),
        }

    def parse(self, html_content: bytes, **kwargs) -> List[Dict[str, Any]]:
        """
        Parse one response from the Crooners listing endpoint.

        Args:
            html_content: Raw JSON bytes from LISTING_URL.
            **kwargs:     Unused.

        Returns:
            List of show dicts, deduplicated by (date, title, venue).
        """
        try:
            data = json.loads(html_content)
        except (json.JSONDecodeError, TypeError, ValueError):
            return []

        rooms, events = self._split_response(data)
        rooms = {str(k): v for k, v in rooms.items()}

        shows: List[Dict[str, Any]] = []
        seen: set = set()
        for ev in events:
            show = self._parse_event(ev, rooms)
            if not show:
                continue
            key = (show['date'], show['title'].lower(), show['venue'])
            if key in seen:
                continue
            seen.add(key)
            shows.append(show)
        return shows
