"""
PhilGEPS Open Opportunities scraper (Selenium)
Variant: auto mode that skips rows whose title already exists in DB
and limits scraping to the latest items for up to 10 pages.

Extracts Publish date, Closing date, Title text and Title URL from the dgSearchResult table
and stores into PostgreSQL. Existing titles are skipped client-side.
"""

import time
import logging
import sys
import traceback
from urllib.parse import urljoin

import psycopg2
from psycopg2.extras import execute_values
from bs4 import BeautifulSoup

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.common.exceptions import (
    NoSuchElementException,
    ElementClickInterceptedException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.chrome.service import Service as ChromeService
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.options import Options

# ---------- CONFIG ----------
PHILGEPS_URL = (
    "https://notices.philgeps.gov.ph/GEPSNONPILOT/Tender/SplashOpportunitiesSearchUI.aspx?menuIndex=3&ClickFrom=OpenOpp&DirectFrom=OpenOpp&SearchDirectFrom=SearchOpenOpp"
)
# DB connection - change these to your settings
DB_CONFIG = {
    "host": "119.8.61.220",
    "dbname": "db_internal",
    "user": "jandres19",
    "password": "m3g@webdev01",
    "port": 5432,
}
HEADLESS = True        # True to run without opening browser window
WAIT_BETWEEN_PAGES = 1.2  # seconds (politeness)
MAX_PAGES = 10
# ---------------------------

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
)


def create_db_table(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
        CREATE TABLE IF NOT EXISTS pg_oppor (
            id SERIAL PRIMARY KEY,
            publish_date TEXT,
            closing_date TEXT,
            title TEXT,
            url TEXT UNIQUE,
            scraped_at TIMESTAMP DEFAULT now()
        );
        """
        )
        conn.commit()


def get_db_connection():
    d = DB_CONFIG
    conn = psycopg2.connect(
        host=d["host"], dbname=d["dbname"], user=d["user"], password=d["password"], port=d.get("port", 5432)
    )
    return conn


def load_existing_titles(conn):
    """Return a set of titles already present in the database."""
    with conn.cursor() as cur:
        cur.execute("SELECT title FROM pg_oppor;")
        rows = cur.fetchall()
        return {r[0] for r in rows if r and r[0] is not None}


def start_driver(headless=True):
    options = Options()
    if headless:
        options.add_argument("--headless=new")
        options.add_argument("--window-size=1920,1080")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-extensions")
    options.add_argument("--user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")
    # Start driver via webdriver-manager (auto-download)
    service = ChromeService(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)
    driver.set_page_load_timeout(60)
    return driver


def parse_table_html(html, base_url):
    """Return list of tuples (publish_date, closing_date, title, full_url)"""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", {"id": "dgSearchResult"})
    results = []
    if not table:
        return results

    rows = table.find_all("tr")
    # skip header row(s). On this site, first row usually header; we'll skip any rows without <td>
    for row in rows:
        cols = row.find_all("td")
        if not cols or len(cols) < 3:
            continue
        publish_date = cols[1].get_text(separator=" ", strip=True)
        closing_date = cols[2].get_text(separator=" ", strip=True)
        link_tag = cols[3].find("a")
        if not link_tag:
            continue
        title = link_tag.get_text(separator=" ", strip=True)
        relative = link_tag.get("href", "")
        full_url = urljoin(base_url, relative)
        results.append((publish_date, closing_date, title, full_url))
    return results


def click_next_button(driver):
    """
    Tries multiple strategies to click the Next button on an ASP.NET pager:
    1) anchor text 'Next>' or 'Next'
    2) anchors that call doPostBack and contain the word Next
    3) last pager link if Next not explicitly present (advance to next page index)
    Returns True if clicked, False if no next found (end).
    """
    try:
        # Strategy 1: Exact 'Next>' or 'Next'
        candidates = driver.find_elements(By.XPATH, "//a[normalize-space(.)='Next>' or normalize-space(.)='Next']")
        for el in candidates:
            if el.is_displayed() and el.is_enabled():
                el.click()
                return True
    except Exception:
        logging.debug("Strategy 1 Next click failed", exc_info=True)

    try:
        # Strategy 2: anchors that have __doPostBack('...') in href/onclick and contain Next
        anchors = driver.find_elements(By.XPATH, "//a[contains(@href,'__doPostBack') or contains(@onclick,'__doPostBack')]")
        for a in anchors:
            try:
                text = a.text.strip().lower()
                if "next" in text or text == ">":
                    if a.is_displayed() and a.is_enabled():
                        a.click()
                        return True
            except StaleElementReferenceException:
                continue
    except Exception:
        logging.debug("Strategy 2 Next click failed", exc_info=True)

    try:
        # Strategy 3: find pager area, click the next index anchor (choose the anchor immediately after the current page marker)
        # Look for pager anchors under the table's parent that contain __doPostBack
        pager_anchors = driver.find_elements(By.XPATH, "//a[contains(@href,'__doPostBack') or contains(@onclick,'__doPostBack')]")
        if len(pager_anchors) >= 1:
            # Try to click the last anchor whose text is a number greater than current page, or just click the first unseen
            for a in pager_anchors:
                try:
                    if a.is_displayed() and a.is_enabled() and a.text.strip().isdigit():
                        # skip numeric page numbers; we want the one after current
                        continue
                except StaleElementReferenceException:
                    continue
            # fallback: click the last pager anchor (often Next or last page)
            last = pager_anchors[-1]
            if last.is_displayed() and last.is_enabled():
                last.click()
                return True
    except Exception:
        logging.debug("Strategy 3 Next click failed", exc_info=True)

    return False


def main():
    # Create table once at the start and load the existing titles for skipping
    existing_titles = set()
    try:
        with get_db_connection() as conn:
            create_db_table(conn)
            existing_titles = load_existing_titles(conn)
            logging.info("Loaded %d existing titles (skip list)", len(existing_titles))
    except psycopg2.Error as e:
        logging.error(f"Database table creation or title load failed: {e}")
        return

    driver = None
    try:
        driver = start_driver(headless=HEADLESS)
        logging.info("Opening PhilGEPS page...")
        driver.get(PHILGEPS_URL)
        time.sleep(1.2)

        page_counter = 1
        total_extracted = 0
        for page_counter in range(1, MAX_PAGES + 1):
            logging.info(f"Processing page {page_counter} ...")
            # give JS a bit to settle
            time.sleep(0.8)

            html = driver.page_source
            scraped = parse_table_html(html, base_url=PHILGEPS_URL)
            logging.info(f"Found {len(scraped)} rows on page {page_counter}")

            # Filter out items whose title already exists
            new_rows = [row for row in scraped if row[2] not in existing_titles]
            skipped_count = len(scraped) - len(new_rows)
            if skipped_count:
                logging.info("Skipping %d rows with existing titles", skipped_count)

            # Bulk insert with ignore duplicates using ON CONFLICT
            if new_rows:
                try:
                    with get_db_connection() as conn, conn.cursor() as cur:
                        insert_query = """
                        INSERT INTO pg_oppor (publish_date, closing_date, title, url)
                        VALUES %s
                        ON CONFLICT (url) DO NOTHING
                        """
                        execute_values(cur, insert_query, new_rows)
                        conn.commit()

                        # Update in-memory title set to avoid reprocessing within this run
                        for _, _, t, _ in new_rows:
                            existing_titles.add(t)

                        # Get total count
                        cur.execute("SELECT COUNT(*) FROM pg_oppor;")
                        total_extracted = cur.fetchone()[0]
                        logging.info(f"Total distinct rows in DB: {total_extracted}")
                except psycopg2.Error as e:
                    logging.error(f"Database operation failed: {e}")
                    # Continue to next page after short wait
                    time.sleep(3)

            # Stop if we already reached the page limit
            if page_counter >= MAX_PAGES:
                logging.info("Reached max page limit (%d). Stopping.", MAX_PAGES)
                break

            # Try to go to next page; if fails, break loop
            clicked = False
            try:
                clicked = click_next_button(driver)
            except Exception as ex:
                logging.warning("Error trying to click next: %s", ex)
                clicked = False

            if not clicked:
                logging.info("No Next button found (end reached). Stopping.")
                break

            # polite wait between pages
            time.sleep(WAIT_BETWEEN_PAGES)

        logging.info(f"Finished scraping. Pages processed: {page_counter}, Total rows: {total_extracted}")

    except Exception as e:
            logging.error("Fatal error: %s", e)
            logging.error(traceback.format_exc())
    finally:
        if driver:
            driver.quit()


if __name__ == "__main__":
    main()


