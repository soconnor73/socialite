import html
import json
from typing import List, Dict, Any, Optional
from .base import BaseParser
from .timeutil import local_datetime_from_ms

BASE_URL = 'https://www.pryesbrewing.com'
EVENTS_URL = BASE_URL + '/events'


class PryesBrewingParser(BaseParser):
    """
    Parser for the Pryes Brewing events page.
    URL: https://www.pryesbrewing.com/events

    This is a Squarespace site whose events collection is now shown as a
    month calendar, so the old list markup ('eventlist-event' articles) is
    gone. Squarespace still serves the collection as JSON:

        /events?format=json&month=january-2027

    which returns that month's events in ``items`` (``startDate``/``endDate``
    are Unix milliseconds). The scraper requests one month at a time.
    """

    def _clean(self, text: str) -> str:
        if not text:
            return ''
        text = html.unescape(str(text))
        text = text.replace('\xa0', ' ').replace('\u2011', '-')
        text = text.replace('\u2018', "'").replace('\u2019', "'")
        text = text.replace('\u201c', '"').replace('\u201d', '"')
        text = text.replace('\u202f', ' ')  # narrow no-break space
        return ' '.join(text.split()).strip()

    def _parse_event(self, ev: Dict) -> Optional[Dict[str, Any]]:
        if not isinstance(ev, dict):
            return None
        title = self._clean(ev.get('title', ''))
        start_ms = ev.get('startDate')
        if not title or not start_ms:
            return None
        try:
            start = local_datetime_from_ms(start_ms)
            end = local_datetime_from_ms(ev.get('endDate') or start_ms)
        except (ValueError, OSError, TypeError, OverflowError):
            return None

        link = ev.get('fullUrl', '')
        if link and not link.startswith('http'):
            link = BASE_URL + link

        hour = start.hour % 12 or 12
        time_str = f"{hour}:{start.minute:02d} {'AM' if start.hour < 12 else 'PM'}"

        return {
            'date': start.date().isoformat(),
            'end_date': max(start.date(), end.date()).isoformat(),
            'venue': 'Pryes Brewing',
            'title': title,
            'tour': 'Brewery Event',
            'support_raw': time_str,
            'artists': [title],
            'link': link,
        }

    def parse(self, html_content: bytes, **kwargs) -> List[Dict[str, Any]]:
        """
        Parse one month of the events collection as Squarespace JSON.

        Args:
            html_content: Raw bytes of /events?format=json&month=<month>-<year>.
            **kwargs:     Unused.
        """
        try:
            data = json.loads(html_content)
        except (json.JSONDecodeError, TypeError, ValueError):
            return []
        if not isinstance(data, dict):
            return []

        raw = data.get('items') or []
        # List-view collections put events under upcoming/past instead.
        if not raw:
            raw = (data.get('upcoming') or []) + (data.get('past') or [])

        shows: List[Dict[str, Any]] = []
        seen: set = set()
        for ev in raw:
            show = self._parse_event(ev)
            if not show:
                continue
            key = (show['date'], show['title'].lower())
            if key not in seen:
                seen.add(key)
                shows.append(show)
        return shows
