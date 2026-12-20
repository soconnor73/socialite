import calendar
import datetime
import html
import json
from typing import List, Dict, Any, Optional, Iterable
from .base import BaseParser

API_BASE = 'https://visitduluth.com/wp-json/kraken/v1/events'
PER_PAGE = 50

_WEEKDAYS = {name: i for i, name in enumerate(
    ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'])}


class VisitDuluthParser(BaseParser):
    """
    Parser for the Visit Duluth events calendar.
    URL: https://visitduluth.com/events/

    The site no longer runs The Events Calendar (Tribe). Events now come from
    the "Kraken" REST endpoint used by its theme:

        /wp-json/kraken/v1/events
            ?start_date=YYYYMMDD&end_date=YYYYMMDD   (Ymd, no dashes)
            &date_filter=true                        (otherwise dates are ignored)
            &per_page=50&page=N

    Kraken returns one object per *event*, not per occurrence. Each carries
    its schedule in ``acf_fields``:

      events_recurrence_options  one_day | daily | specific_dates | weekly |
                                 monthly_by_dotw | (others: treated as a range)
      event_start_date / event_end_date   Ymd bounds of the whole series
      event_start_time / event_end_time   HH:MM:SS
      event_specific_dates   [{date: Ymd, start_time, all_day}, ...]
      event_weekly           [{days_of_the_week: [monday, ...], start_time, all_day}]
      monthly_by_dotw        [{week_number: "1".."5"|"last", day_of_the_week, start_time}]
      exclusion_dates        [{date: Ymd}, ...]  (when event_pattern_has_exclusions)

    This parser expands specific-date, weekly and monthly series into one
    show per occurrence inside [start_date, end_date] (passed by the scraper),
    so a weekly trivia night doesn't appear as one year-long "ongoing" event.
    ``daily`` series (e.g. a holiday light festival) stay a single show with a
    date range, which the calendar renders as ongoing.
    """

    def _clean(self, text: str) -> str:
        if not text:
            return ''
        text = html.unescape(str(text))
        text = text.replace('\xa0', ' ').replace('\u2011', '-')
        text = text.replace('\u2018', "'").replace('\u2019', "'")
        text = text.replace('\u201c', '"').replace('\u201d', '"')
        return ' '.join(text.split()).strip()

    @staticmethod
    def _ymd(value) -> Optional[datetime.date]:
        try:
            return datetime.datetime.strptime(str(value), '%Y%m%d').date()
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _fmt_time(raw, all_day=False) -> str:
        if all_day:
            return 'All day'
        try:
            t = datetime.datetime.strptime(str(raw), '%H:%M:%S')
        except (ValueError, TypeError):
            return ''
        hour = t.hour % 12 or 12
        return f"{hour}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"

    @staticmethod
    def _days(lo: datetime.date, hi: datetime.date) -> Iterable[datetime.date]:
        d = lo
        while d <= hi:
            yield d
            d += datetime.timedelta(days=1)

    @staticmethod
    def _nth_weekday(year: int, month: int, weekday: int, week_number) -> Optional[datetime.date]:
        days = [d for d in range(1, calendar.monthrange(year, month)[1] + 1)
                if datetime.date(year, month, d).weekday() == weekday]
        wn = str(week_number).strip().lower()
        if wn == 'last':
            return datetime.date(year, month, days[-1])
        try:
            n = int(wn)
        except ValueError:
            return None
        return datetime.date(year, month, days[n - 1]) if 1 <= n <= len(days) else None

    def _occurrences(self, acf: Dict, lo: datetime.date, hi: datetime.date):
        """
        Yield (start, end, time_str) occurrences of one event that fall in
        [lo, hi]. ``lo``/``hi`` are already clipped to the series bounds.
        """
        kind = acf.get('events_recurrence_options') or 'one_day'
        default_time = self._fmt_time(acf.get('event_start_time'),
                                      bool(acf.get('events_event_all_day')))
        excluded = set()
        for x in acf.get('exclusion_dates') or []:
            d = self._ymd(x.get('date')) if isinstance(x, dict) else None
            if d:
                excluded.add(d)

        if kind == 'specific_dates':
            for entry in acf.get('event_specific_dates') or []:
                if not isinstance(entry, dict):
                    continue
                d = self._ymd(entry.get('date'))
                if d and lo <= d <= hi and d not in excluded:
                    yield d, d, self._fmt_time(entry.get('start_time'), bool(entry.get('all_day'))) or default_time

        elif kind == 'weekly':
            for rule in acf.get('event_weekly') or []:
                if not isinstance(rule, dict):
                    continue
                wanted = {_WEEKDAYS[w.lower()] for w in rule.get('days_of_the_week') or []
                          if str(w).lower() in _WEEKDAYS}
                t = self._fmt_time(rule.get('start_time'), bool(rule.get('all_day'))) or default_time
                for d in self._days(lo, hi):
                    if d.weekday() in wanted and d not in excluded:
                        yield d, d, t

        elif kind == 'monthly_by_dotw':
            for rule in acf.get('monthly_by_dotw') or []:
                if not isinstance(rule, dict):
                    continue
                wd = _WEEKDAYS.get(str(rule.get('day_of_the_week', '')).lower())
                if wd is None:
                    continue
                t = self._fmt_time(rule.get('start_time'), bool(rule.get('all_day'))) or default_time
                y, m = lo.year, lo.month
                while (y, m) <= (hi.year, hi.month):
                    d = self._nth_weekday(y, m, wd, rule.get('week_number'))
                    if d and lo <= d <= hi and d not in excluded:
                        yield d, d, t
                    y, m = (y + 1, 1) if m == 12 else (y, m + 1)

        else:
            # one_day, daily, and any pattern we don't expand: one show
            # spanning the series' own dates (the scraper's window filter
            # keeps it only if the range overlaps the window).
            start = self._ymd(acf.get('event_start_date'))
            end = self._ymd(acf.get('event_end_date')) or start
            if start:
                yield start, max(start, end), default_time

    def _parse_api_event(self, ev: Dict, win_start: datetime.date,
                         win_end: datetime.date) -> List[Dict[str, Any]]:
        if not isinstance(ev, dict):
            return []
        acf = ev.get('acf_fields') or {}
        if not isinstance(acf, dict):
            return []

        title_obj = ev.get('title')
        title = self._clean(title_obj.get('rendered', '') if isinstance(title_obj, dict) else title_obj)
        if not title:
            return []

        series_start = self._ymd(acf.get('event_start_date'))
        series_end = self._ymd(acf.get('event_end_date')) or series_start
        if not series_start:
            return []
        lo, hi = max(series_start, win_start), min(series_end, win_end)

        meta = ev.get('events_meta') or {}
        venues = meta.get('venue') if isinstance(meta, dict) else None
        venue = ''
        if isinstance(venues, list) and venues and isinstance(venues[0], dict):
            venue = self._clean(venues[0].get('name', ''))
        venue = venue or 'Duluth'

        cost = self._clean(acf.get('events_cost_text', ''))
        link = ev.get('permalink') or acf.get('events_url', '')

        shows = []
        for start, end, time_str in self._occurrences(acf, lo, hi):
            shows.append({
                'date': start.isoformat(),
                'end_date': end.isoformat(),
                'venue': venue,
                'title': title,
                'tour': 'Duluth Event',
                'support_raw': f"{time_str}  {cost}".strip(),
                'artists': [title],
                'link': link,
            })
        return shows

    def parse(self, html_content: bytes, **kwargs) -> List[Dict[str, Any]]:
        """
        Parse one page of the Kraken events API.

        Args:
            html_content: Raw JSON bytes of one API page (a JSON list).
            start_date:   datetime.date, start of the scrape window (default today).
            end_date:     datetime.date, end of the scrape window (default +120 days).

        Returns:
            List of show dicts, one per occurrence for recurring series.
        """
        win_start = kwargs.get('start_date') or datetime.date.today()
        win_end = kwargs.get('end_date') or (win_start + datetime.timedelta(days=120))
        try:
            data = json.loads(html_content)
        except (json.JSONDecodeError, TypeError, ValueError):
            return []
        if not isinstance(data, list):
            return []

        shows: List[Dict[str, Any]] = []
        seen: set = set()
        for ev in data:
            for show in self._parse_api_event(ev, win_start, win_end):
                key = (show['date'], show['title'].lower(), show['venue'])
                if key not in seen:
                    seen.add(key)
                    shows.append(show)
        return shows
