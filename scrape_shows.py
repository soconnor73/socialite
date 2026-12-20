import datetime
import time
import json
import urllib.parse
import urllib.request
import urllib.error
import os
import gzip
import zlib

from parsers import get_parser

# Applied to every outbound fetch so a slow/hostile upstream can't hang the
# weekly scrape job indefinitely.
REQUEST_TIMEOUT = 30

# Hard cap on paginated API loops that otherwise trust a server-supplied
# `total` field to know when to stop — a misbehaving/hostile response could
# otherwise keep such a loop running unbounded.
MAX_PAGES_PER_WINDOW = 50

# Retries for HTTP 429/503. Kept small: the weekly job hits ~30 sites in a row,
# and a site that's still refusing after this is better skipped than hammered.
MAX_FETCH_RETRIES = 2
RETRY_BASE_DELAY_SECONDS = 15
RETRY_MAX_DELAY_SECONDS = 60

# Fetched pages are cached under raw_html/ so repeated runs while developing
# don't re-hit every site. Many cache filenames only encode a month (or nothing
# at all), so without expiry the weekly cron job would keep re-parsing the
# first week's pages forever. Anything older than this is deleted at startup.
RAW_CACHE_DIR = 'raw_html'
RAW_CACHE_MAX_AGE_SECONDS = 12 * 60 * 60

# Sources whose sites now refuse automated requests. They are skipped by the
# scraper and their old output files are deleted, so stale events don't linger
# in events.json. The parsers stay in the repo so a source can be turned back
# on if the site offers an official feed or API. Do not work around the block.
DISABLED_SITES = {
    'guthrie_theater': 'Cloudflare bot challenge on every page',
    'minnesota_orchestra': 'Cloudflare bot challenge on every page',
    'utepils_brewery': 'Cloudflare returns 429 for every request',
    'fillmore_minneapolis': 'returns 429 to non-browser clients',
}


def prune_raw_cache(cache_dir=RAW_CACHE_DIR, max_age=RAW_CACHE_MAX_AGE_SECONDS):
    """Delete cached responses older than max_age seconds."""
    if not os.path.isdir(cache_dir):
        return 0
    cutoff = time.time() - max_age
    removed = 0
    for name in os.listdir(cache_dir):
        path = os.path.join(cache_dir, name)
        try:
            if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except OSError as e:
            print(f"Could not remove stale cache file {path}: {e}")
    if removed:
        print(f"Removed {removed} stale cached responses from {cache_dir}/")
    return removed

def get_page_content(url):
    print(f"Fetching: {url}")
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
        'Accept-Encoding': 'gzip, deflate'
    }
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(MAX_FETCH_RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as response:
                return decode_body(response.read(),
                                   response.info().get('Content-Encoding'))
        except urllib.error.HTTPError as e:
            # Back off and retry when the site says we're going too fast
            # (429) or it's briefly unavailable (503), honouring Retry-After.
            if e.code in (429, 503) and attempt < MAX_FETCH_RETRIES:
                delay = retry_delay_seconds(e.headers.get('Retry-After'), attempt)
                print(f"HTTP {e.code} from {url}; retrying in {delay}s")
                time.sleep(delay)
                continue
            print(f"Error fetching {url}: {e}")
            return None
        except Exception as e:
            print(f"Error fetching {url}: {e}")
            return None
    return None


def decode_body(content, content_encoding):
    """
    Undo the response's Content-Encoding. Some CDNs ignore Accept-Encoding
    and send a cached Brotli body regardless (Grand Casino Arena's does, via a
    malformed Vary header), so handle br as well as gzip/deflate.
    """
    enc = (content_encoding or '').strip().lower()
    try:
        if enc == 'gzip' or content[:2] == b'\x1f\x8b':
            return gzip.decompress(content)
        if enc == 'deflate':
            try:
                return zlib.decompress(content)
            except zlib.error:
                return zlib.decompress(content, -zlib.MAX_WBITS)  # raw deflate
        if enc == 'br':
            import brotli
            return brotli.decompress(content)
    except Exception as e:
        print(f"Could not decode {enc or 'unlabelled'} response body: {e}")
        return None
    return content


def retry_delay_seconds(retry_after, attempt):
    """Seconds to wait before a retry: Retry-After if sane, else backoff."""
    try:
        delay = int(str(retry_after).strip())
    except (TypeError, ValueError):
        delay = RETRY_BASE_DELAY_SECONDS * (2 ** attempt)
    return max(1, min(delay, RETRY_MAX_DELAY_SECONDS))

def get_month_windows(start_date, end_date):
    windows = []
    curr = start_date
    while curr <= end_date:
        if curr.month == 12:
            next_month = datetime.date(curr.year + 1, 1, 1)
        else:
            next_month = datetime.date(curr.year, curr.month + 1, 1)
        month_end = next_month - datetime.timedelta(days=1)
        range_end = min(month_end, end_date)
        windows.append((curr.strftime('%Y-%m-%d'), range_end.strftime('%Y-%m-%d')))
        curr = next_month
    return windows

def get_month_strings(start_date, end_date):
    months = []
    curr = datetime.date(start_date.year, start_date.month, 1)
    while curr <= end_date:
        months.append(curr.strftime('%Y-%m'))
        if curr.month == 12:
            curr = datetime.date(curr.year + 1, 1, 1)
        else:
            curr = datetime.date(curr.year, curr.month + 1, 1)
    return months

def get_first_avenue_months(start_date, end_date):
    months = []
    curr = datetime.date(start_date.year, start_date.month, 1)
    while curr <= end_date:
        months.append((curr.year, curr.month, curr.strftime('%Y%m01')))
        if curr.month == 12:
            curr = datetime.date(curr.year + 1, 1, 1)
        else:
            curr = datetime.date(curr.year, curr.month + 1, 1)
    return months

def get_twins_months(start_date, end_date):
    months = []
    curr = datetime.date(start_date.year, start_date.month, 1)
    while curr <= end_date:
        months.append((curr.year, curr.month, curr.strftime('%Y-%m')))
        if curr.month == 12:
            curr = datetime.date(curr.year + 1, 1, 1)
        else:
            curr = datetime.date(curr.year, curr.month + 1, 1)
    return months

def scrape_site(site_name, start_date, end_date):
    print(f"\n--- Scraping {site_name} from {start_date} to {end_date} ---")
    
    try:
        parser = get_parser(site_name)
    except Exception as e:
        print(f"Failed to load parser for {site_name}: {e}")
        return

    all_shows = []

    if site_name == 'first_avenue':
        months_to_query = get_first_avenue_months(start_date, end_date)
        for year, month, start_date_str in months_to_query:
            filepath = f"raw_html/shows_{start_date_str}.html"
            html = None
            if os.path.exists(filepath):
                print(f"Using cached file: {filepath}")
                with open(filepath, 'rb') as f:
                    html = f.read()
            else:
                url = f"https://first-avenue.com/shows?post_type=event&start_date={start_date_str}"
                html = get_page_content(url)
                if html:
                    os.makedirs("raw_html", exist_ok=True)
                    with open(filepath, "wb") as f:
                        f.write(html)
                    time.sleep(1)
            if html:
                shows = parser.parse(html, year=year)
                print(f"Parsed {len(shows)} shows from {start_date_str}")
                all_shows.extend(shows)
                
    elif site_name == 'grand_casino_arena':
        filepath = "raw_html/grand_casino_events.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.grandcasinoarena.com/events"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from grandcasinoarena.com")
            all_shows.extend(shows)

    elif site_name == 'acme_comedy_club':
        filepath = "raw_html/acme_comedy_club.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://acmecomedycompany.com/"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from acmecomedycompany.com")
            all_shows.extend(shows)

    elif site_name == 'guthrie_theater':
        filepath = "raw_html/guthrie_theater.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.guthrietheater.org/"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from guthrietheater.org")
            all_shows.extend(shows)

    elif site_name == 'minneapolis':
        page = 1
        max_pages = 100 # Increased safeguard page limit to support the full 60-day window
        
        while page <= max_pages:
            filepath = f"raw_html/minneapolis_page_{page}.html"
            html = None
            if os.path.exists(filepath):
                print(f"Using cached file: {filepath}")
                with open(filepath, 'rb') as f:
                    html = f.read()
            else:
                url = f"https://www.minneapolis.org/calendar/?page={page}&"
                html = get_page_content(url)
                if html:
                    os.makedirs("raw_html", exist_ok=True)
                    with open(filepath, "wb") as f:
                        f.write(html)
                    time.sleep(1)
                    
            if not html:
                break
                
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from page {page}")
            if not shows:
                break
                
            all_shows.extend(shows)
            
            # Check if all shows on this page start after the target end_date
            all_past_target = True
            for show in shows:
                show_start = datetime.date.fromisoformat(show['date'])
                if show_start <= end_date:
                    all_past_target = False
                    break
                    
            if all_past_target:
                print(f"Stopping pagination: all shows on page {page} start after {end_date}")
                break
                
            page += 1

    elif site_name == 'mn_united_fc':
        filepath = "raw_html/mnufc_schedule.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.mnufc.com/schedule/"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html, start_date=start_date, end_date=end_date)
            print(f"Parsed {len(shows)} shows from mnufc.com")
            all_shows.extend(shows)

    elif site_name == 'minnesota_twins':
        months_to_query = get_twins_months(start_date, end_date)
        for year, month, date_str in months_to_query:
            filepath = f"raw_html/twins_schedule_{date_str}.html"
            html = None
            if os.path.exists(filepath):
                print(f"Using cached file: {filepath}")
                with open(filepath, 'rb') as f:
                    html = f.read()
            else:
                url = f"https://www.mlb.com/twins/schedule/{date_str}"
                html = get_page_content(url)
                if html:
                    os.makedirs("raw_html", exist_ok=True)
                    with open(filepath, "wb") as f:
                        f.write(html)
                    time.sleep(1)
            if html:
                shows = parser.parse(html, year=year, month=month)
                print(f"Parsed {len(shows)} shows from {date_str}")
                all_shows.extend(shows)

    elif site_name == 'target_center':
        filepath = "raw_html/target_center_events.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.targetcenter.com/events"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from targetcenter.com")
            all_shows.extend(shows)

    elif site_name == 'minnesota_orchestra':
        filepath = "raw_html/orchestra_calendar.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.minnesotaorchestra.org/tickets/calendar"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from minnesotaorchestra.org")
            all_shows.extend(shows)

    elif site_name == 'hennepin_arts':
        filepath = "raw_html/hennepin_arts.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://hennepinarts.org/whats-on/event-calendar"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from hennepinarts.org")
            all_shows.extend(shows)

    elif site_name == 'us_bank_stadium':
        filepath = "raw_html/us_bank_stadium.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.usbankstadium.com/events"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from usbankstadium.com")
            all_shows.extend(shows)

    elif site_name == 'northrop_auditorium':
        filepath = "raw_html/northrop_auditorium.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.northrop.umn.edu/upcoming-events"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from northrop.umn.edu")
            all_shows.extend(shows)

    elif site_name == 'ordway_theater':
        filepath = "raw_html/ordway.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://ordway.org/events/"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from ordway.org")
            all_shows.extend(shows)

    elif site_name == 'visit_stpaul':
        filepath = "raw_html/visit_stpaul.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.visitsaintpaul.com/events-calendar/"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from visitsaintpaul.com")
            all_shows.extend(shows)

    elif site_name == 'dakota_jazz_club':
        # Dakota uses a monthly calendar view
        months_to_fetch = get_month_strings(start_date, end_date)
        for month_str in months_to_fetch:
            filepath = f"raw_html/dakota_jazz_club_{month_str}.html"
            html = None
            if os.path.exists(filepath):
                print(f"Using cached file: {filepath}")
                with open(filepath, 'rb') as f:
                    html = f.read()
            else:
                url = f"https://www.dakotacooks.com/events/month/{month_str}/"
                html = get_page_content(url)
                if html:
                    os.makedirs("raw_html", exist_ok=True)
                    with open(filepath, "wb") as f:
                        f.write(html)
                    time.sleep(1)
            if html:
                shows = parser.parse(html)
                print(f"Parsed {len(shows)} shows from dakotacooks.com ({month_str})")
                all_shows.extend(shows)

    elif site_name == 'berlin_jazz_club':
        filepath = "raw_html/berlin_jazz_club.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.berlinmpls.com/calendar"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from berlinmpls.com")
            all_shows.extend(shows)

    elif site_name == 'crooners':
        # Crooners' calendar is fed by a custom Eventbrite-backed REST endpoint
        # (the old Tribe month pages now 404). One request returns about four
        # months of upcoming events, covering the whole scrape window.
        from parsers.crooners import LISTING_URL
        filepath = f"raw_html/crooners_listing_{start_date.isoformat()}.json"
        raw = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                raw = f.read()
        else:
            raw = get_page_content(LISTING_URL)
            if raw:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(raw)
                time.sleep(1)
        if raw:
            shows = parser.parse(raw)
            print(f"Parsed {len(shows)} shows from croonersmn.com")
            all_shows.extend(shows)

    elif site_name == 'visit_duluth':
        # Visit Duluth's events come from its theme's "Kraken" REST endpoint
        # (the old Tribe API now 404s). Dates must be Ymd and date_filter=true,
        # or the date range is ignored. The parser expands recurring series
        # into per-date shows within [start_date, end_date].
        from parsers.visit_duluth import API_BASE, PER_PAGE
        s_ymd, e_ymd = start_date.strftime('%Y%m%d'), end_date.strftime('%Y%m%d')
        page = 1
        while page <= MAX_PAGES_PER_WINDOW:
            filepath = f"raw_html/visit_duluth_kraken_{s_ymd}_{e_ymd}_p{page}.json"
            raw = None
            if os.path.exists(filepath):
                print(f"Using cached file: {filepath}")
                with open(filepath, 'rb') as f:
                    raw = f.read()
            else:
                url = (f"{API_BASE}?start_date={s_ymd}&end_date={e_ymd}"
                       f"&date_filter=true&per_page={PER_PAGE}&page={page}")
                raw = get_page_content(url)
                if raw:
                    os.makedirs("raw_html", exist_ok=True)
                    with open(filepath, 'wb') as f:
                        f.write(raw)
                    time.sleep(0.5)
            if not raw:
                break
            shows = parser.parse(raw, start_date=start_date, end_date=end_date)
            print(f"Parsed {len(shows)} shows from visitduluth.com (p{page})")
            all_shows.extend(shows)
            # A short (or non-list) page means this was the last one.
            try:
                page_items = json.loads(raw)
            except ValueError:
                break
            if not isinstance(page_items, list) or len(page_items) < PER_PAGE:
                break
            page += 1

    elif site_name == 'castle_danger_brewery':
        # Castle Danger Brewery uses Tribe REST API
        api_base = 'https://castledangerbrewery.com/wp-json/tribe/events/v1/events'
        month_windows = get_month_windows(start_date, end_date)
        for (w_start, w_end) in month_windows:
            page = 1
            while page <= MAX_PAGES_PER_WINDOW:
                cache_key = f"{w_start}_{w_end}_p{page}"
                filepath = f"raw_html/castle_danger_brewery_{cache_key}.json"
                raw = None
                if os.path.exists(filepath):
                    print(f"Using cached file: {filepath}")
                    with open(filepath, 'rb') as f:
                        raw = f.read()
                else:
                    url = (f"{api_base}?start_date={w_start}&end_date={w_end}"
                           f"&per_page=50&page={page}")
                    raw = get_page_content(url)
                    if raw:
                        os.makedirs("raw_html", exist_ok=True)
                        with open(filepath, 'wb') as f:
                            f.write(raw)
                        time.sleep(0.5)
                if not raw:
                    break
                shows = parser.parse(raw)
                print(f"Parsed {len(shows)} shows from castledangerbrewery.com ({w_start} p{page})")
                all_shows.extend(shows)
                # Check if more pages exist
                try:
                    import json as _json
                    data = _json.loads(raw)
                    total = int(data.get('total', 0))
                    fetched_so_far = (page - 1) * 50 + len(shows)
                    if fetched_so_far >= total:
                        break
                except Exception:
                    break
                page += 1

    elif site_name == 'luminary_arts_center':
        # Luminary Arts Center uses Tribe REST API
        api_base = 'https://luminaryartscenter.com/wp-json/tribe/events/v1/events'
        month_windows = get_month_windows(start_date, end_date)
        for (w_start, w_end) in month_windows:
            page = 1
            while page <= MAX_PAGES_PER_WINDOW:
                cache_key = f"{w_start}_{w_end}_p{page}"
                filepath = f"raw_html/luminary_arts_center_{cache_key}.json"
                raw = None
                if os.path.exists(filepath):
                    print(f"Using cached file: {filepath}")
                    with open(filepath, 'rb') as f:
                        raw = f.read()
                else:
                    url = (f"{api_base}?start_date={w_start}&end_date={w_end}"
                           f"&per_page=50&page={page}")
                    raw = get_page_content(url)
                    if raw:
                        os.makedirs("raw_html", exist_ok=True)
                        with open(filepath, 'wb') as f:
                            f.write(raw)
                        time.sleep(0.5)
                if not raw:
                    break
                shows = parser.parse(raw)
                print(f"Parsed {len(shows)} shows from luminaryartscenter.com ({w_start} p{page})")
                all_shows.extend(shows)
                # Check if more pages exist
                try:
                    import json as _json
                    data = _json.loads(raw)
                    total = int(data.get('total', 0))
                    fetched_so_far = (page - 1) * 50 + len(shows)
                    if fetched_so_far >= total:
                        break
                except Exception:
                    break
                page += 1

    elif site_name == 'utepils_brewery':
        # Utepils Brewery uses Tribe REST API
        api_base = 'https://www.utepilsbrewing.com/wp-json/tribe/events/v1/events'
        month_windows = get_month_windows(start_date, end_date)
        for (w_start, w_end) in month_windows:
            page = 1
            while page <= MAX_PAGES_PER_WINDOW:
                cache_key = f"{w_start}_{w_end}_p{page}"
                filepath = f"raw_html/utepils_brewery_{cache_key}.json"
                raw = None
                if os.path.exists(filepath):
                    print(f"Using cached file: {filepath}")
                    with open(filepath, 'rb') as f:
                        raw = f.read()
                else:
                    url = (f"{api_base}?start_date={w_start}&end_date={w_end}"
                           f"&per_page=50&page={page}")
                    raw = get_page_content(url)
                    if raw:
                        os.makedirs("raw_html", exist_ok=True)
                        with open(filepath, 'wb') as f:
                            f.write(raw)
                        time.sleep(0.5)
                if not raw:
                    break
                shows = parser.parse(raw)
                print(f"Parsed {len(shows)} shows from utepilsbrewing.com ({w_start} p{page})")
                all_shows.extend(shows)
                # Check if more pages exist
                try:
                    import json as _json
                    data = _json.loads(raw)
                    total = int(data.get('total', 0))
                    fetched_so_far = (page - 1) * 50 + len(shows)
                    if fetched_so_far >= total:
                        break
                except Exception:
                    break
                page += 1

    elif site_name == 'pryes_brewing':
        # Squarespace events collection, now a month calendar: fetch each
        # month in the window as JSON (?format=json&month=january-2027).
        from parsers.pryes_brewing import EVENTS_URL
        for month_str in get_month_strings(start_date, end_date):
            year, month = (int(x) for x in month_str.split('-'))
            month_param = f"{datetime.date(year, month, 1).strftime('%B').lower()}-{year}"
            filepath = f"raw_html/pryes_brewing_{month_str}.json"
            raw = None
            if os.path.exists(filepath):
                print(f"Using cached file: {filepath}")
                with open(filepath, 'rb') as f:
                    raw = f.read()
            else:
                raw = get_page_content(f"{EVENTS_URL}?format=json&month={month_param}")
                if raw:
                    os.makedirs("raw_html", exist_ok=True)
                    with open(filepath, "wb") as f:
                        f.write(raw)
                    time.sleep(1)
            if raw:
                shows = parser.parse(raw)
                print(f"Parsed {len(shows)} shows from pryesbrewing.com ({month_str})")
                all_shows.extend(shows)

    elif site_name == 'mncba_workshops':
        filepath = "raw_html/mncba_workshops.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://mnbookarts.org/category/adult-workshops"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from mnbookarts.org")
            all_shows.extend(shows)

    elif site_name == 'coch_cooking_classes':
        filepath = "raw_html/coch_cooking_classes.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://cooksofcrocushill.com/cooking-classes/upcoming-classes/"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from cooksofcrocushill.com")
            all_shows.extend(shows)

    elif site_name == 'dame_errant_clay':
        filepath = "raw_html/dame_errant_clay.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.dameerrant.com/workshopsandevents"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from dameerrant.com")
            all_shows.extend(shows)

    elif site_name == 'mpls_parks':
        # Minneapolis Parks uses Tribe REST API
        api_base = 'https://www.minneapolisparks.org/wp-json/tribe/events/v1/events'
        month_windows = get_month_windows(start_date, end_date)
        for (w_start, w_end) in month_windows:
            page = 1
            while page <= MAX_PAGES_PER_WINDOW:
                cache_key = f"{w_start}_{w_end}_p{page}"
                filepath = f"raw_html/mpls_parks_{cache_key}.json"
                raw = None
                if os.path.exists(filepath):
                    print(f"Using cached file: {filepath}")
                    with open(filepath, 'rb') as f:
                        raw = f.read()
                else:
                    # Filter by category 316 (Events- All)
                    url = (f"{api_base}?start_date={w_start}&end_date={w_end}"
                           f"&categories=316&per_page=50&page={page}")
                    raw = get_page_content(url)
                    if raw:
                        os.makedirs("raw_html", exist_ok=True)
                        with open(filepath, 'wb') as f:
                            f.write(raw)
                        time.sleep(0.5)
                if not raw:
                    break
                shows = parser.parse(raw)
                print(f"Parsed {len(shows)} shows from minneapolisparks.org ({w_start} p{page})")
                all_shows.extend(shows)
                # Check if more pages exist
                try:
                    import json as _json
                    data = _json.loads(raw)
                    total = int(data.get('total', 0))
                    fetched_so_far = (page - 1) * 50 + len(shows)
                    if fetched_so_far >= total:
                        break
                except Exception:
                    break
                page += 1

    elif site_name == 'trylon_cinema':
        filepath = "raw_html/trylon_cinema.ics"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://calendar.google.com/calendar/ical/htl8o9ddvffma2gqn5m0e5clis%40group.calendar.google.com/public/basic.ics"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from trylon.org (via Google Calendar ICS)")
            all_shows.extend(shows)

    elif site_name == 'parkway_theater':
        filepath = "raw_html/parkway_theater.json"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://theparkwaytheater.com/all-events?format=json"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from theparkwaytheater.com (Squarespace API)")
            all_shows.extend(shows)

    elif site_name == 'fillmore_minneapolis':
        filepath = "raw_html/fillmore_minneapolis.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.fillmoreminneapolis.com/shows"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from fillmoreminneapolis.com (JSON-LD)")
            all_shows.extend(shows)

    elif site_name == 'litt_pinball_bar':
        filepath = "raw_html/litt_pinball.json"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://littpinballbar.com/events-2?format=json"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from littpinballbar.com (events-2)")
            all_shows.extend(shows)

    elif site_name == 'train_ride':
        filepath = "raw_html/trainride.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://trainride.org/all-rides/"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html, start_date=start_date, end_date=end_date)
            print(f"Parsed {len(shows)} shows from trainride.org")
            all_shows.extend(shows)

    elif site_name == 'mn_state_fair_grandstand':
        filepath = "raw_html/mn_state_fair_grandstand.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.mnstatefair.org/grandstand"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html)
            print(f"Parsed {len(shows)} shows from mnstatefair.org")
            all_shows.extend(shows)

    elif site_name == 'fathom_events':
        filepath = "raw_html/fathom.html"
        html = None
        if os.path.exists(filepath):
            print(f"Using cached file: {filepath}")
            with open(filepath, 'rb') as f:
                html = f.read()
        else:
            url = "https://www.fathomentertainment.com/"
            html = get_page_content(url)
            if html:
                os.makedirs("raw_html", exist_ok=True)
                with open(filepath, "wb") as f:
                    f.write(html)
                time.sleep(1)
        if html:
            shows = parser.parse(html, today=start_date)
            print(f"Parsed {len(shows)} shows from fathomentertainment.com")
            all_shows.extend(shows)

    # Filter shows to target 60-day window
    # Supports both single dates and date range checks
    filtered_shows = []
    for show in all_shows:
        s_date = datetime.date.fromisoformat(show['date'])
        # If show doesn't have an end_date, fall back to start date
        e_date = datetime.date.fromisoformat(show['end_date']) if show.get('end_date') else s_date
        
        # Check if the show's date range [s_date, e_date] overlaps with the target [start_date, end_date]
        if s_date <= end_date and e_date >= start_date:
            filtered_shows.append(show)

    print(f"Total shows collected: {len(all_shows)}")
    print(f"Total shows in 60-day window: {len(filtered_shows)}")

    # Name of the output file reflects the parser
    os.makedirs("events", exist_ok=True)
    output_filename = os.path.join("events", f"{site_name.replace('_', '-')}-events.json")
    
    with open(output_filename, 'w', encoding='utf-8') as f:
        json.dump({
            'metadata': {
                'site': site_name,
                'scraping_time': datetime.datetime.now().isoformat(),
                'start_date_range': start_date.isoformat(),
                'end_date_range': end_date.isoformat(),
                'total_shows_extracted': len(filtered_shows)
            },
            'shows': filtered_shows
        }, f, indent=2, ensure_ascii=False)

    print(f"Structured data saved to {output_filename}")

def main():
    import sys
    # Set target timeframe: 120 days starting today
    start_date = datetime.date.today()
    end_date = start_date + datetime.timedelta(days=120)
    prune_raw_cache()
    
    # List of sites to scrape
    sites_to_scrape = ['first_avenue', 'grand_casino_arena', 'acme_comedy_club', 'guthrie_theater', 'minneapolis', 'mn_united_fc', 'minnesota_twins', 'target_center', 'minnesota_orchestra', 'hennepin_arts', 'us_bank_stadium', 'northrop_auditorium', 'ordway_theater', 'visit_stpaul', 'dakota_jazz_club', 'berlin_jazz_club', 'crooners', 'visit_duluth', 'luminary_arts_center', 'utepils_brewery', 'pryes_brewing', 'mncba_workshops', 'coch_cooking_classes', 'dame_errant_clay', 'mpls_parks', 'trylon_cinema', 'parkway_theater', 'fillmore_minneapolis', 'litt_pinball_bar', 'castle_danger_brewery', 'train_ride', 'mn_state_fair_grandstand', 'fathom_events']
    
    for site, reason in DISABLED_SITES.items():
        stale = os.path.join("events", f"{site.replace('_', '-')}-events.json")
        if os.path.exists(stale):
            os.remove(stale)
            print(f"Removed {stale} ({site} is disabled: {reason})")

    if len(sys.argv) > 1:
        target_site = sys.argv[1]
        if target_site in DISABLED_SITES:
            print(f"{target_site} is disabled: {DISABLED_SITES[target_site]}")
            sys.exit(1)
        if target_site in sites_to_scrape:
            sites_to_scrape = [target_site]
        else:
            print(f"Unknown site: {target_site}. Available: {sites_to_scrape}")
            sys.exit(1)
            
    for site in sites_to_scrape:
        if site in DISABLED_SITES:
            continue
        scrape_site(site, start_date, end_date)

if __name__ == "__main__":
    main()
