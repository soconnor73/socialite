"""Offline checks for VisitDuluthParser's recurrence expansion (no network)."""
import datetime
import json
import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from parsers.visit_duluth import VisitDuluthParser

WIN_START = datetime.date(2026, 12, 20)
WIN_END = datetime.date(2027, 4, 19)


def event(title, acf, venue='Test Venue'):
    return {
        'title': {'rendered': title},
        'permalink': f'https://visitduluth.com/event/{title.lower().replace(" ", "-")}/',
        'acf_fields': acf,
        'events_meta': {'venue': [{'name': venue}] if venue else []},
    }


def parse(*events):
    shows = VisitDuluthParser().parse(json.dumps(list(events)).encode(),
                                      start_date=WIN_START, end_date=WIN_END)
    return [(s['date'], s['end_date'], s['support_raw']) for s in shows]


# one_day
assert parse(event('Play', {'events_recurrence_options': 'one_day', 'event_start_date': '20261220',
                            'event_end_date': '20261220', 'event_start_time': '14:00:00'})) == \
    [('2026-12-20', '2026-12-20', '2:00 PM')]

# daily stays one ranged show (rendered as ongoing), even if it started before the window
assert parse(event('Lights', {'events_recurrence_options': 'daily', 'event_start_date': '20261119',
                              'event_end_date': '20270103', 'event_start_time': '17:00:00',
                              'events_cost_text': '$20'})) == [('2026-11-19', '2027-01-03', '5:00 PM  $20')]

# specific_dates: only dates inside the window, each with its own time
assert parse(event('Fest', {'events_recurrence_options': 'specific_dates', 'event_start_date': '20250719',
                            'event_end_date': '20270717', 'event_specific_dates': [
                                {'date': '20250719', 'start_time': '15:00:00'},
                                {'date': '20270130', 'start_time': '10:00:00'},
                                {'date': '20270717', 'start_time': '14:00:00'}]})) == \
    [('2027-01-30', '2027-01-30', '10:00 AM')]

# weekly: clipped to the series end, with exclusions honoured
weekly = parse(event('Trivia', {'events_recurrence_options': 'weekly', 'event_start_date': '20260105',
                                'event_end_date': '20270125', 'event_pattern_has_exclusions': True,
                                'exclusion_dates': [{'date': '20261228'}],
                                'event_weekly': [{'days_of_the_week': ['monday'], 'start_time': '18:00:00'}]}))
assert [d for d, _, _ in weekly] == ['2026-12-21', '2027-01-04', '2027-01-11', '2027-01-18', '2027-01-25'], weekly

# monthly_by_dotw: 3rd Tuesday and last Friday
third_tue = parse(event('Pinball', {'events_recurrence_options': 'monthly_by_dotw', 'event_start_date': '20261215',
                                    'event_end_date': '20271116', 'monthly_by_dotw': [
                                        {'week_number': '3', 'day_of_the_week': 'tuesday', 'start_time': '19:30:00'}]}))
assert [d for d, _, _ in third_tue] == ['2027-01-19', '2027-02-16', '2027-03-16'], third_tue
last_fri = parse(event('Jam', {'events_recurrence_options': 'monthly_by_dotw', 'event_start_date': '20260101',
                               'event_end_date': '20271231', 'monthly_by_dotw': [
                                   {'week_number': 'last', 'day_of_the_week': 'friday'}]}))
assert [d for d, _, _ in last_fri] == ['2026-12-25', '2027-01-29', '2027-02-26', '2027-03-26'], last_fri

# venue fallback, all-day label, and garbage input
assert VisitDuluthParser().parse(json.dumps([event('X', {'events_recurrence_options': 'one_day',
                                 'event_start_date': '20270101', 'events_event_all_day': True}, venue=None)]).encode(),
                                 start_date=WIN_START, end_date=WIN_END)[0]['venue'] == 'Duluth'
assert parse(event('Y', {'events_recurrence_options': 'one_day', 'event_start_date': '20270101',
                         'events_event_all_day': True}))[0][2] == 'All day'
assert VisitDuluthParser().parse(b'{"code":"invalid_date_format"}') == []
assert VisitDuluthParser().parse(b'not json') == []

print('test_visit_duluth: all checks passed')
