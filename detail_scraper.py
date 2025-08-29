"""
PhilGEPS Detail Scraper
Scrapes detailed information from opportunity URLs for specific keywords
and stores into oppor_dtl table with foreign key reference to pg_oppor.

Usage:
    python detail_scraper.py
"""

import time
import logging
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin
import threading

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
    WebDriverException,
)
from selenium.webdriver.chrome.service import Service as ChromeService
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.options import Options

# ---------- CONFIG ----------
# DB connection - change these to your settings
DB_CONFIG = {
    "host": "119.8.61.220",
    "dbname": "db_internal",
    "user": "jandres19",
    "password": "m3g@webdev01",
    "port": 5432,
}

# Keywords to search for in title column
SEARCH_KEYWORDS = ["sardine", "tuna", "noodle", "coffee", "truck", "canned", "food", "drink", "logistic", "transport"]

# Selenium settings
HEADLESS = True
MAX_WORKERS = 3  # Number of concurrent scrapers
TIMEOUT = 30  # Page load timeout in seconds
# ---------------------------

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
)

# Global progress tracking
progress_lock = threading.Lock()
total_urls = 0
processed_urls = 0
failed_urls = 0


def check_and_fix_table_structure(conn):
    """Check and fix the oppor_dtl table structure"""
    with conn.cursor() as cur:
        try:
            # Check if unique constraint exists
            cur.execute("""
                SELECT constraint_name 
                FROM information_schema.table_constraints 
                WHERE table_name = 'oppor_dtl' 
                AND constraint_type = 'UNIQUE' 
                AND constraint_name = 'oppor_dtl_oppor_id_unique'
            """)
            
            if not cur.fetchone():
                # Add unique constraint
                logging.info("Adding unique constraint on oppor_id...")
                cur.execute("""
                    ALTER TABLE oppor_dtl 
                    ADD CONSTRAINT oppor_dtl_oppor_id_unique UNIQUE (oppor_id)
                """)
                conn.commit()
                logging.info("Unique constraint added successfully")
            else:
                logging.info("Unique constraint already exists")
                
        except psycopg2.Error as e:
            logging.warning(f"Could not add unique constraint: {e}")
            # Continue anyway, the table should still work
            pass


def create_detail_table(conn):
    """Create the oppor_dtl table if it doesn't exist"""
    with conn.cursor() as cur:
        # First create the table
        cur.execute(
            """
        CREATE TABLE IF NOT EXISTS oppor_dtl (
            id SERIAL PRIMARY KEY,
            oppor_id INTEGER REFERENCES pg_oppor(id) ON DELETE CASCADE,
            reference_no TEXT,
            abstract_text TEXT,
            budget TEXT,
            procure_mode TEXT,
            aod TEXT,
            client TEXT,
            contact_person TEXT,
            scraped_at TIMESTAMP DEFAULT now(),
            status TEXT DEFAULT 'success',
            error_message TEXT
        );
        """
        )
        
        # Add unique constraint on oppor_id if it doesn't exist
        try:
            cur.execute("""
                ALTER TABLE oppor_dtl 
                ADD CONSTRAINT oppor_dtl_oppor_id_unique UNIQUE (oppor_id)
            """)
        except psycopg2.errors.DuplicateTable:
            # Constraint already exists
            pass
        
        conn.commit()
        
        # Double-check and fix table structure
        check_and_fix_table_structure(conn)


def get_db_connection():
    """Get database connection"""
    d = DB_CONFIG
    try:
        conn = psycopg2.connect(
            host=d["host"], 
            dbname=d["dbname"], 
            user=d["user"], 
            password=d["password"], 
            port=d.get("port", 5432),
            # Add connection parameters to prevent SSL issues
            sslmode='prefer',
            connect_timeout=30,
            keepalives=1,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=5
        )
        return conn
    except psycopg2.Error as e:
        logging.error(f"Database connection failed: {e}")
        raise


def cleanup_failed_records():
    """Clean up failed records older than 1 hour to allow retry"""
    try:
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute("""
                DELETE FROM oppor_dtl 
                WHERE status = 'error' 
                AND scraped_at < NOW() - INTERVAL '1 hour'
            """)
            deleted_count = cur.rowcount
            if deleted_count > 0:
                logging.info(f"Cleaned up {deleted_count} old failed records")
            conn.commit()
    except Exception as e:
        logging.warning(f"Could not cleanup failed records: {e}")


def get_opportunities_with_keywords():
    """Get opportunities that contain the specified keywords in title and exclude already processed ones"""
    try:
        with get_db_connection() as conn, conn.cursor() as cur:
            # Build dynamic query for multiple keywords
            keyword_conditions = []
            for keyword in SEARCH_KEYWORDS:
                keyword_conditions.append(f"LOWER(title) LIKE '%{keyword.lower()}%'")
            
            # Query to get opportunities with keywords that are NOT already in oppor_dtl table
            query = f"""
            SELECT id, url FROM pg_oppor 
            WHERE {' OR '.join(keyword_conditions)}
            AND id NOT IN (
                SELECT DISTINCT oppor_id FROM oppor_dtl 
                WHERE oppor_id IS NOT NULL
            )
            ORDER BY id
            """
            
            cur.execute(query)
            results = cur.fetchall()
            logging.info(f"Found {len(results)} opportunities with keywords: {SEARCH_KEYWORDS}")
            logging.info(f"Excluding opportunities that already have detail records in oppor_dtl table")
            return results
    except psycopg2.Error as e:
        logging.error(f"Database query failed: {e}")
        return []


def start_driver():
    """Start a new Chrome driver instance"""
    options = Options()
    if HEADLESS:
        options.add_argument("--headless=new")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-images")  # Disable images for faster loading
    options.add_argument("--disable-web-security")  # Disable web security for better compatibility
    options.add_argument("--allow-running-insecure-content")  # Allow mixed content
    options.add_argument("--ignore-ssl-errors")  # Ignore SSL errors
    options.add_argument("--ignore-certificate-errors")  # Ignore certificate errors
    options.add_argument("--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")
    
    try:
        service = ChromeService(ChromeDriverManager().install())
        driver = webdriver.Chrome(service=service, options=options)
        driver.set_page_load_timeout(TIMEOUT)
        return driver
    except Exception as e:
        logging.error(f"Failed to start Chrome driver: {e}")
        # Fallback: try without webdriver-manager
        try:
            driver = webdriver.Chrome(options=options)
            driver.set_page_load_timeout(TIMEOUT)
            return driver
        except Exception as e2:
            logging.error(f"Fallback Chrome driver also failed: {e2}")
            raise


def scrape_opportunity_details(oppor_id, url):
    """Scrape detailed information from a single opportunity URL"""
    driver = None
    try:
        driver = start_driver()
        logging.debug(f"Scraping URL: {url}")
        
        driver.get(url)
        time.sleep(2)  # Wait for page to load
        
        # Parse the page
        soup = BeautifulSoup(driver.page_source, 'html.parser')
        
        # Extract the required data
        data = {
            'oppor_id': oppor_id,
            'reference_no': extract_text(soup, 'lblDisplayReferenceNo'),
            'abstract_text': extract_text(soup, 'lblAbstractText'),
            'budget': extract_text(soup, 'lblDisplayBudget'),
            'procure_mode': extract_text(soup, 'lblDisplayProcureMode'),
            'aod': extract_text(soup, 'lblDisplayAOD'),
            'client': extract_text(soup, 'lblDisplayClient'),
            'contact_person': extract_text(soup, 'lblDisplayContactPerson'),
        }
        
        return data, None
        
    except Exception as e:
        error_msg = f"Error scraping {url}: {str(e)}"
        logging.error(error_msg)
        return None, error_msg
    finally:
        if driver:
            try:
                driver.quit()
            except:
                pass


def extract_text(soup, primary_id):
    """Extract text from element with primary_id"""
    try:
        # Try primary ID first
        element = soup.find(id=primary_id)
        if element:
            return element.get_text(strip=True)
        
        # Try by label text
        label = soup.find('label', string=lambda text: text and primary_id in text)
        if label:
            return label.get_text(strip=True)
            
        return ""
    except:
        return ""


def insert_opportunity_detail(data, error_message=None):
    """Insert scraped data into oppor_dtl table"""
    try:
        with get_db_connection() as conn, conn.cursor() as cur:
            if error_message:
                # Insert error record
                cur.execute("""
                    INSERT INTO oppor_dtl (oppor_id, status, error_message)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (oppor_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    error_message = EXCLUDED.error_message,
                    scraped_at = now()
                """, (data['oppor_id'], 'error', error_message))
            else:
                # Insert success record
                cur.execute("""
                    INSERT INTO oppor_dtl (
                        oppor_id, reference_no, abstract_text, budget, 
                        procure_mode, aod, client, contact_person
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (oppor_id) DO UPDATE SET
                        reference_no = EXCLUDED.reference_no,
                        abstract_text = EXCLUDED.abstract_text,
                        budget = EXCLUDED.budget,
                        procure_mode = EXCLUDED.procure_mode,
                        aod = EXCLUDED.aod,
                        client = EXCLUDED.client,
                        contact_person = EXCLUDED.contact_person,
                        status = 'success',
                        error_message = NULL,
                        scraped_at = now()
                """, (
                    data['oppor_id'], data['reference_no'], data['abstract_text'],
                    data['budget'], data['procure_mode'], data['aod'],
                    data['client'], data['contact_person']
                ))
            
            conn.commit()
            return True
    except psycopg2.Error as e:
        logging.error(f"Database insert failed: {e}")
        # Try to rollback if possible
        try:
            if 'conn' in locals():
                conn.rollback()
        except:
            pass
        return False
    except Exception as e:
        logging.error(f"Unexpected error during insert: {e}")
        return False


def update_progress(success=True):
    """Update global progress counters"""
    global processed_urls, failed_urls
    with progress_lock:
        processed_urls += 1
        if not success:
            failed_urls += 1
        
        # Show progress
        progress = (processed_urls / total_urls) * 100
        logging.info(f"Progress: {processed_urls}/{total_urls} ({progress:.1f}%) - Success: {processed_urls - failed_urls}, Failed: {failed_urls}")


def scrape_worker(opportunity):
    """Worker function for scraping a single opportunity"""
    oppor_id, url = opportunity
    
    try:
        data, error = scrape_opportunity_details(oppor_id, url)
        
        if data and not error:
            success = insert_opportunity_detail(data)
            update_progress(success)
            return True
        else:
            success = insert_opportunity_detail({'oppor_id': oppor_id}, error)
            update_progress(False)
            return False
            
    except Exception as e:
        logging.error(f"Worker error for opportunity {oppor_id}: {e}")
        success = insert_opportunity_detail({'oppor_id': oppor_id}, str(e))
        update_progress(False)
        return False


def main():
    """Main function to orchestrate the scraping process"""
    global total_urls, processed_urls, failed_urls
    
    logging.info("Starting PhilGEPS Detail Scraper...")
    logging.info(f"Searching for keywords: {SEARCH_KEYWORDS}")
    
    # Clean up old failed records
    cleanup_failed_records()
    
    # Create detail table
    try:
        with get_db_connection() as conn:
            create_detail_table(conn)
            logging.info("Detail table created/verified successfully")
            
            # Verify table structure
            check_and_fix_table_structure(conn)
            
    except psycopg2.Error as e:
        logging.error(f"Failed to create/verify detail table: {e}")
        logging.error("Please check your database connection and permissions")
        return
    except Exception as e:
        logging.error(f"Unexpected error during table setup: {e}")
        return
    
    # Get opportunities to scrape
    try:
        opportunities = get_opportunities_with_keywords()
        if not opportunities:
            logging.info("No new opportunities found to scrape")
            return
    except Exception as e:
        logging.error(f"Failed to get opportunities: {e}")
        return
    
    total_urls = len(opportunities)
    processed_urls = 0
    failed_urls = 0
    
    logging.info(f"Starting to scrape {total_urls} opportunities with {MAX_WORKERS} workers...")
    logging.info("Note: This may take several minutes depending on the number of URLs...")
    
    # Use ThreadPoolExecutor for concurrent scraping
    try:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            # Submit all tasks
            future_to_opportunity = {
                executor.submit(scrape_worker, opp): opp 
                for opp in opportunities
            }
            
            # Process completed tasks
            for future in as_completed(future_to_opportunity):
                try:
                    future.result()
                except Exception as e:
                    logging.error(f"Task failed with exception: {e}")
    except Exception as e:
        logging.error(f"ThreadPoolExecutor error: {e}")
    
    # Final summary
    logging.info("=" * 50)
    logging.info("SCRAPING COMPLETED!")
    logging.info(f"Total opportunities processed: {total_urls}")
    logging.info(f"Successful: {processed_urls - failed_urls}")
    logging.info(f"Failed: {failed_urls}")
    if total_urls > 0:
        success_rate = ((processed_urls - failed_urls) / total_urls * 100)
        logging.info(f"Success rate: {success_rate:.1f}%")
    else:
        logging.info("Success rate: N/A (no opportunities processed)")
    logging.info("=" * 50)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logging.info("Scraping interrupted by user")
    except Exception as e:
        logging.error(f"Fatal error: {e}")
        logging.error(traceback.format_exc())
        sys.exit(1)
