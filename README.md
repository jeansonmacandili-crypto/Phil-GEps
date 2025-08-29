# PhilGEPS Web Scraping System

This system scrapes PhilGEPS (Philippine Government Electronic Procurement System) opportunities and extracts detailed information from specific URLs.

## Files Overview

- **`app.py`** - Main scraper that extracts basic opportunity data from the main search page
- **`detail_scraper.py`** - Detail scraper that extracts specific information from opportunity URLs
- **`run_scraper.bat`** - Windows batch file to easily run the detail scraper
- **`requirements.txt`** - Python dependencies

## How It Works

### 1. Main Scraper (`app.py`)
- Scrapes the main PhilGEPS opportunities search page
- Extracts: publish date, closing date, title, and URL
- Stores data in `pg_oppor` table
- Handles pagination automatically

### 2. Detail Scraper (`detail_scraper.py`)
- Searches for opportunities containing specific keywords: **sardine**, **tuna**, **noodle**, **coffee**
- Scrapes detailed information from each opportunity URL
- Extracts the following data:
  - Reference Number (`lblDisplayReferenceNo`)
  - Abstract Text (`lblAbstractText`)
  - Budget (`lblDisplayBudget`)
  - Procurement Mode (`lblDisplayProcureMode`)
  - AOD (`lblDisplayAOD`)
  - Client (`lblDisplayClient`)
  - Contact Person (`lblDisplayContactPerson`)
- Stores data in `oppor_dtl` table with foreign key reference to `pg_oppor`

## Database Schema

### `pg_oppor` Table
```sql
CREATE TABLE pg_oppor (
    id SERIAL PRIMARY KEY,
    publish_date TEXT,
    closing_date TEXT,
    title TEXT,
    url TEXT UNIQUE,
    scraped_at TIMESTAMP DEFAULT now()
);
```

### `oppor_dtl` Table
```sql
CREATE TABLE oppor_dtl (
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
```

## Usage

### Prerequisites
1. Install Python 3.7+
2. Install dependencies: `pip install -r requirements.txt`
3. Ensure Chrome browser is installed
4. Update database connection settings in both scripts if needed

### Running the Scrapers

#### Option 1: Command Line
```bash
# Run main scraper first (to populate pg_oppor table)
python app.py

# Then run detail scraper
python detail_scraper.py
```

#### Option 2: Windows Batch File
```bash
# Double-click run_scraper.bat or run from command line
run_scraper.bat
```

## Features

- **Concurrent Scraping**: Uses multiple threads for faster processing
- **Progress Tracking**: Shows real-time progress in terminal
- **Error Handling**: Gracefully handles failed scrapes and stores error messages
- **Duplicate Prevention**: Only scrapes new opportunities (skips already processed ones)
- **Background Processing**: Runs in background with headless Chrome
- **Resume Capability**: Can be stopped and resumed without losing progress

## Configuration

Edit the following variables in `detail_scraper.py`:

```python
# Keywords to search for
SEARCH_KEYWORDS = ["sardine", "tuna", "noodle", "coffee"]

# Database connection
DB_CONFIG = {
    "host": "your_host",
    "dbname": "your_database",
    "user": "your_username",
    "password": "your_password",
    "port": 5432,
}

# Scraping settings
MAX_WORKERS = 3  # Number of concurrent scrapers
TIMEOUT = 30     # Page load timeout
HEADLESS = True  # Run without browser window
```

## Output

The scraper will show progress in the terminal:
```
2024-01-15 10:30:00 INFO Starting PhilGEPS Detail Scraper...
2024-01-15 10:30:00 INFO Searching for keywords: ['sardine', 'tuna', 'noodle', 'coffee']
2024-01-15 10:30:01 INFO Detail table created/verified successfully
2024-01-15 10:30:01 INFO Found 25 opportunities with keywords: ['sardine', 'tuna', 'noodle', 'coffee']
2024-01-15 10:30:01 INFO Starting to scrape 25 opportunities with 3 workers...
2024-01-15 10:30:05 INFO Progress: 1/25 (4.0%) - Success: 1, Failed: 0
2024-01-15 10:30:08 INFO Progress: 2/25 (8.0%) - Success: 2, Failed: 0
...
2024-01-15 10:35:00 INFO ==================================================
2024-01-15 10:35:00 INFO SCRAPING COMPLETED!
2024-01-15 10:35:00 INFO Total opportunities processed: 25
2024-01-15 10:35:00 INFO Successful: 23
2024-01-15 10:35:00 INFO Failed: 2
2024-01-15 10:35:00 INFO Success rate: 92.0%
2024-01-15 10:35:00 INFO ==================================================
```

## Troubleshooting

### Database Issues
If you encounter database constraint errors, run the fix script first:
```bash
python fix_db.py
```

### Connection Issues
- **Chrome Driver Issues**: The script automatically downloads the correct Chrome driver
- **Database Connection**: Verify your database credentials and network connectivity
- **SSL Issues**: The script now includes SSL error handling and connection keepalives
- **Memory Issues**: Reduce `MAX_WORKERS` if you encounter memory problems
- **Timeout Issues**: Increase `TIMEOUT` value for slower websites

### Testing Your Setup
Before running the main scraper, test your database connection:
```bash
python test_db.py
```

This will verify:
- Database connectivity
- Table structure
- Required constraints
- Data availability

## Notes

- The scraper is designed to be polite and won't overwhelm the target website
- Failed scrapes are logged with error messages for debugging
- The system can be safely interrupted and resumed
- All scraped data includes timestamps for tracking purposes
