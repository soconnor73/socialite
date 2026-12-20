# Socialite 📅

Socialite is a Twin Cities and Duluth event aggregator of upcoming shows, concerts, classes, and sports matches from multiple local venues into a unified interactive feed.

---

## 🚀 Getting Started

### 1. Run the Scrapers & Aggregator
To crawl all configured venues and refresh the consolidated database:

```bash
# Run the scraper (pulls events for the next 120 days dynamically)
python scrape_shows.py

# Aggregate all individual venue outputs into a unified events.json
python aggregate_events.py
```

### 2. Launch the Web Application
Since the front-end is built with vanilla HTML, modern HSL CSS variables, and native ES6 Javascript, you can run it using any simple local HTTP server:

```bash
# Serve the directory locally
python -m http.server 8000
```
Open `http://localhost:8000` in your web browser to interact with the application.

---

## 🎨 Front-end Features

- **Dynamic Navigation Toggles**: Swap between a grid calendar and a chronological list feed.
- **Advanced Filtering**: Filter events instantly by date range, textual search queries, and specific source venues.
- **Aesthetic Premium Styling**: Crafted with rich colors, glassmorphism, responsive grids, custom typography (Google Fonts - Outfit), and subtle micro-animations.

---

## 🛠️ Application Structure

### Scraper System
- **[scrape_shows.py](file:///C:/Users/oconn/Documents/Code/Socialite/scrape_shows.py)**: The main runner for site scraping. Dynamically calculates month windows relative to the run date, executes requests, caches responses under `raw_html/` to minimize remote load, and outputs site-specific JSON lists.
- **[aggregate_events.py](file:///C:/Users/oconn/Documents/Code/Socialite/aggregate_events.py)**: Traverses individual venue JSON lists and merges them into `events.json` with de-duplication.

### Parser Architecture
All parsers inherit from `BaseParser` in `parsers/base.py` and are registered in `parsers/__init__.py`. They fall into four primary categories:

1. **WordPress Tribe REST API Parsers**:
   - *Venues*: Luminary Arts Center, Minneapolis Parks & Rec.
   - *Design*: Fetch clean JSON responses from WordPress Tribe Calendar REST endpoints, parsing paginated collections.
2. **Squarespace Layout Parsers**:
   - *Venues*: Pryes Brewing (events JSON, fetched month by month), MNCBA Workshops (Summary Blocks), Dame Errant Clay (Event Lists).
   - *Design*: Parse Squarespace-specific HTML layouts using BeautifulSoup.
3. **Custom HTML Layout Parsers**:
   - *Venues*: First Avenue, Dakota Jazz Club, Hennepin Arts, etc.
   - *Design*: Custom tag selectors tailored to the specific raw layouts of those websites.
4. **Site-Specific JSON API Parsers**:
   - *Venues*: Crooners (custom Eventbrite listing endpoint), Visit Duluth (theme's Kraken events endpoint; recurring series are expanded into one show per date).
   - *Design*: Fetch the JSON endpoint each site's own calendar page uses.

---

## 📍 Configured Sources

| Key Name | Venue Title | Color Token | Color Hint |
| :--- | :--- | :--- | :--- |
| `first_avenue` | First Avenue | `#e11d48` | Rose Red |
| `grand_casino_arena` | Grand Casino Arena | `#84cc16` | Lime Green |
| `acme_comedy_club` | Acme Comedy Club | `#3b82f6` | Royal Blue |
| `minneapolis` | Minneapolis.org | `#8b5cf6` | Violet |
| `mn_united_fc` | MN United FC | `#06b6d4` | Cyan |
| `minnesota_twins` | Minnesota Twins | `#ef4444` | Red |
| `target_center` | Target Center | `#f43f5e` | Rose |
| `hennepin_arts` | Hennepin Arts | `#f59e0b` | Yellow/Amber |
| `us_bank_stadium` | U.S. Bank Stadium | `#eab308` | Gold |
| `northrop_auditorium` | Northrop Auditorium | `#991b1b` | Crimson |
| `ordway_theater` | Ordway Theater | `#0d9488` | Teal |
| `visit_stpaul` | Visit Saint Paul | `#2563eb` | Blue |
| `dakota_jazz_club` | Dakota Jazz Club | `#d97706` | Amber |
| `berlin_jazz_club` | Berlin Jazz Club | `#7c3aed` | Purple |
| `crooners` | Crooners Supper Club | `#be185d` | Pink |
| `visit_duluth` | Visit Duluth | `#0891b2` | Cyan/Lake Teal |
| `luminary_arts_center` | Luminary Arts Center | `#f97316` | Bright Orange |
| `pryes_brewing` | Pryes Brewing | `#b45309` | Copper/Bronze |
| `mncba_workshops` | MNCBA Workshops | `#dc2626` | MCBA Crimson |
| `coch_cooking_classes` | CoCH Cooking Classes | `#9a3412` | Terracotta |
| `dame_errant_clay` | Dame Errant Clay | `#a21caf` | Fuchsia Clay |
| `mpls_parks` | MPLS Parks & Rec | `#059669` | Emerald Green |

### Disabled sources

These sites now block automated requests, so the scraper skips them
(see `DISABLED_SITES` in `scrape_shows.py`). Their parsers are kept in case
the site offers an official feed or API later.

| Key Name | Venue | Reason |
| :--- | :--- | :--- |
| `guthrie_theater` | Guthrie Theater | Cloudflare bot challenge |
| `minnesota_orchestra` | Minnesota Orchestra | Cloudflare bot challenge |
| `utepils_brewery` | Utepils Brewery | Cloudflare 429 on every request |
| `fillmore_minneapolis` | The Fillmore Minneapolis | 429 to non-browser clients (Ticketmaster's Discovery API would be the supported route) |

---

## 🐳 Docker Deployment

You can package and run Socialite in a lightweight Linux Docker container with automated weekly scraping.

### 1. Build the Docker Image
Navigate to the root directory and build the image:
```bash
docker build -t socialite-app -f docker/Dockerfile .
```

### 2. Run the Container
Run the container, mapping port 80 of the container to port 8080 (or any preferred port) on your host:
```bash
docker run -d -p 8080:80 --name socialite socialite-app
```
Access the application at `http://localhost:8080`.

### 3. Verification & Cron Jobs
- **Automatic Scrapes**: Inside the container, a cron daemon automatically runs the scraper and aggregator scripts every **Sunday at midnight (00:00)**.
- **Log Routing**: The cron task redirects stdout and stderr output to `/proc/1/fd/1`. This maps the script logs directly to Docker container output logs.
- **Viewing Logs**: To monitor crawler activity and check the cron output in real-time, view the container logs:
  ```bash
  docker logs socialite
  ```

### 4. How the Scraper Schedule Works Internally
- **Cron Definition**: The scheduling is managed by the `/etc/cron.d/socialite-cron` file inside the container, containing:
  ```cron
  0 0 * * 0 cd /app && /usr/local/bin/python scrape_shows.py && /usr/local/bin/python aggregate_events.py > /proc/1/fd/1 2>&1
  ```
- **Dockerfile Setup**: The `Dockerfile` copies `docker/cronjob` to the system cron directory, sets proper permissions, and registers it:
  ```dockerfile
  RUN cp /app/docker/cronjob /etc/cron.d/socialite-cron \
      && chmod 0644 /etc/cron.d/socialite-cron \
      && crontab /etc/cron.d/socialite-cron
  ```
- **Entrypoint execution**: When the container spins up, `docker/entrypoint.sh` starts the background `cron` daemon before launching `nginx` in the foreground:
  ```bash
  #!/bin/sh
  cron
  nginx -g "daemon off;"
  ```

