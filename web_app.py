from flask import Flask, render_template, request, redirect, url_for, jsonify, session, flash
import psycopg2
import math
import os
import sys
import threading
import subprocess
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps


# ---------- CONFIG ----------
DB_CONFIG = {
    "host": "119.8.61.220",
    "dbname": "db_internal",
    "user": "jandres19",
    "password": "m3g@webdev01",
    "port": 5432,
}
# ---------------------------

# Add secret key for sessions
app = Flask(__name__)
app.secret_key = 'your-secret-key-here-change-in-production'

KEYWORDS = ["sardine", "tuna", "noodle", "coffee", "truck", "canned", "food", "drink", "logistic", "transport"]

def get_db_connection():
    d = DB_CONFIG
    return psycopg2.connect(
        host=d["host"],
        dbname=d["dbname"],
        user=d["user"],
        password=d["password"],
        port=d.get("port", 5432),
    )

def create_users_table():
    """Create the pg_users table if it doesn't exist"""
    try:
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS pg_users (
                    id SERIAL PRIMARY KEY,
                    first_name VARCHAR(100) NOT NULL,
                    last_name VARCHAR(100) NOT NULL,
                    email VARCHAR(255) UNIQUE NOT NULL,
                    contact_num VARCHAR(20),
                    username VARCHAR(100) UNIQUE NOT NULL,
                    password VARCHAR(255) NOT NULL,
                    role VARCHAR(50) DEFAULT 'user',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            conn.commit()
            print("Users table created successfully")
    except Exception as e:
        print(f"Error creating users table: {e}")

def login_required(f):
    """Decorator to require login for protected routes"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


def get_paginated_data(base_query, params, page, per_page):
    """Get paginated data with total count"""
    # Get total count
    count_query = f"SELECT COUNT(*) FROM ({base_query}) AS subquery"
    
    with get_db_connection() as conn, conn.cursor() as cur:
        cur.execute(count_query, params)
        total_count = cur.fetchone()[0]
        
        # Calculate pagination
        total_pages = math.ceil(total_count / per_page)
        offset = (page - 1) * per_page
        
        # Get paginated data
        paginated_query = f"{base_query} LIMIT {per_page} OFFSET {offset}"
        cur.execute(paginated_query, params)
        rows = cur.fetchall()
        
        return rows, total_count, total_pages


@app.route("/")
def index():
    return redirect(url_for("opportunities"))


@app.route("/login", methods=["GET", "POST"])
def login():
    # If already authenticated, do not allow visiting login page
    if 'user_id' in session:
        flash("You're already signed in. Please logout first.", "info")
        return redirect(url_for("opportunities"))
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        
        if not username or not password:
            flash("Please enter both username and password", "error")
            return render_template("login.html")
        
        try:
            with get_db_connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT id, username, password, first_name, last_name, role FROM pg_users WHERE username = %s", (username,))
                user = cur.fetchone()
                
                if user and check_password_hash(user[2], password):
                    session['user_id'] = user[0]
                    session['username'] = user[1]
                    session['first_name'] = user[3]
                    session['last_name'] = user[4]
                    session['role'] = user[5]
                    flash(f"Welcome back, {user[3]}!", "success")
                    return redirect(url_for("opportunities"))
                else:
                    flash("Invalid username or password", "error")
        except Exception as e:
            flash("An error occurred during login", "error")
            print(f"Login error: {e}")
        
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        first_name = request.form.get("first_name")
        last_name = request.form.get("last_name")
        email = request.form.get("email")
        contact_num = request.form.get("contact_num")
        username = request.form.get("username")
        password = request.form.get("password")
        confirm_password = request.form.get("confirm_password")
        role = request.form.get("role")
        
        # Validation
        if not all([first_name, last_name, email, username, password, confirm_password, role]):
            flash("All fields are required", "error")
            return render_template("register.html")
        
        if password != confirm_password:
            flash("Passwords do not match", "error")
            return render_template("register.html")
        
        if len(password) < 6:
            flash("Password must be at least 6 characters long", "error")
            return render_template("register.html")
        
        # Validate role
        valid_roles = ["Super Admin", "Admin", "User"]
        if role not in valid_roles:
            flash("Invalid role selected", "error")
            return render_template("register.html")
        
        try:
            with get_db_connection() as conn, conn.cursor() as cur:
                # Check if username or email already exists
                cur.execute("SELECT id FROM pg_users WHERE username = %s OR email = %s", (username, email))
                if cur.fetchone():
                    flash("Username or email already exists", "error")
                    return render_template("register.html")
                
                # Hash password and insert user
                hashed_password = generate_password_hash(password)
                cur.execute("""
                    INSERT INTO pg_users (first_name, last_name, email, contact_num, username, password, role)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """, (first_name, last_name, email, contact_num, username, hashed_password, role))
                
                conn.commit()
                flash("Registration successful! Please login.", "success")
                return redirect(url_for("login"))
                
        except Exception as e:
            flash("An error occurred during registration", "error")
            print(f"Registration error: {e}")
    
    return render_template("register.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out", "info")
    return redirect(url_for("login"))


@app.route("/opportunities")
@login_required
def opportunities():
    q = request.args.get("q", "").strip()
    page = int(request.args.get("page", 1))
    per_page = int(request.args.get("per_page", 10))
    sort = request.args.get("sort", "publish_date")
    direction = request.args.get("dir", "desc").lower()
    from_date_str = request.args.get("from_date", "").strip()
    to_date_str = request.args.get("to_date", "").strip()
    from_date = None
    to_date = None
    # Accept ISO (yyyy-mm-dd) from input[type=date]
    if from_date_str:
        try:
            from datetime import date
            parts = [int(p) for p in from_date_str.split("-")]
            from_date = date(parts[0], parts[1], parts[2])
        except Exception:
            from_date = None
    if to_date_str:
        try:
            from datetime import date
            parts = [int(p) for p in to_date_str.split("-")]
            to_date = date(parts[0], parts[1], parts[2])
        except Exception:
            to_date = None

    # Validate page and per_page
    page = max(1, page)
    per_page = max(1, min(100, per_page))  # Limit between 1 and 100

    # Whitelist for sortable columns: map to SQL expressions
    sortable_columns = {
        "publish_date": "o.publish_date",
        "closing_date": "o.closing_date",
        "title": "o.title",
        "reference_no": "d.reference_no",
        "abstract_text": "d.abstract_text",
        "budget": "d.budget",
        "procure_mode": "d.procure_mode",
        "aod": "d.aod",
        "client": "d.client",
        "contact_person": "d.contact_person",
    }

    sort_expr = sortable_columns.get(sort, "o.publish_date")
    dir_keyword = "ASC" if direction == "asc" else "DESC"

    # Build base query: only rows with a matching detail (INNER JOIN)
    base_query = (
        """
        SELECT 
            o.publish_date,
            o.closing_date,
            o.title,
            d.reference_no,
            d.abstract_text,
            d.budget,
            d.procure_mode,
            d.aod,
            d.client,
            d.contact_person,
            o.url as bid_url
        FROM pg_oppor o
        INNER JOIN oppor_dtl d ON d.oppor_id = o.id
        """
    )

    params = []
    where_clauses = []
    # Always filter by configured keywords in title
    if KEYWORDS:
        keyword_subclauses = []
        for kw in KEYWORDS:
            keyword_subclauses.append("o.title ILIKE %s")
            params.append(f"%{kw}%")
        where_clauses.append("(" + " OR ".join(keyword_subclauses) + ")")

    if q:
        like = f"%{q}%"
        # Search across relevant columns
        where_clauses.append(
            "(o.publish_date ILIKE %s OR o.closing_date ILIKE %s OR o.title ILIKE %s "
            "OR d.reference_no ILIKE %s OR d.abstract_text ILIKE %s OR d.budget ILIKE %s "
            "OR d.procure_mode ILIKE %s OR d.aod ILIKE %s OR d.client ILIKE %s OR d.contact_person ILIKE %s)"
        )
        params.extend([like] * 10)

    # Date range filter on publish_date (inclusive) with robust string parsing
    date_expr = (
        "CASE "
        "WHEN o.publish_date ~ '^[0-9]{2}/[0-9]{2}/[0-9]{4}$' THEN to_date(o.publish_date, 'DD/MM/YYYY') "
        "WHEN o.publish_date ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN to_date(o.publish_date, 'YYYY-MM-DD') "
        "ELSE NULL END"
    )
    if from_date and to_date:
        where_clauses.append(f"(({date_expr}) BETWEEN %s AND %s)")
        params.extend([from_date, to_date])
    elif from_date:
        where_clauses.append(f"(({date_expr}) >= %s)")
        params.append(from_date)
    elif to_date:
        where_clauses.append(f"(({date_expr}) <= %s)")
        params.append(to_date)

    # Primary ORDER BY is the selected sort, with tiebreaker on id for stability
    order_clause = f" ORDER BY {sort_expr} {dir_keyword} NULLS LAST, o.id DESC"

    if where_clauses:
        base_query += " WHERE " + " AND ".join(where_clauses)
    base_query += order_clause

    # Get paginated data
    rows, total_count, total_pages = get_paginated_data(base_query, params, page, per_page)

    # Calculate pagination info
    start_item = (page - 1) * per_page + 1
    end_item = min(page * per_page, total_count)

    return render_template("opportunities.html", 
                         rows=rows, 
                         q=q, 
                         page=page, 
                         per_page=per_page,
                         total_count=total_count,
                         total_pages=total_pages,
                         start_item=start_item,
                         end_item=end_item,
                         sort=sort,
                         direction=direction,
                         from_date=from_date_str,
                         to_date=to_date_str)


@app.route("/all_opportunities")
@login_required
def all_opportunities():
    q = request.args.get("q", "").strip()
    page = int(request.args.get("page", 1))
    per_page = int(request.args.get("per_page", 10))
    sort = request.args.get("sort", "publish_date")
    direction = request.args.get("dir", "desc").lower()
    from_date_str = request.args.get("from_date", "").strip()
    to_date_str = request.args.get("to_date", "").strip()
    from_date = None
    to_date = None
    # Accept ISO (yyyy-mm-dd) from input[type=date]
    if from_date_str:
        try:
            from datetime import date
            parts = [int(p) for p in from_date_str.split("-")]
            from_date = date(parts[0], parts[1], parts[2])
        except Exception:
            from_date = None
    if to_date_str:
        try:
            from datetime import date
            parts = [int(p) for p in to_date_str.split("-")]
            to_date = date(parts[0], parts[1], parts[2])
        except Exception:
            to_date = None

    # Validate page and per_page
    page = max(1, page)
    per_page = max(1, min(100, per_page))  # Limit between 1 and 100

    # Whitelist for sortable columns: map to SQL expressions
    sortable_columns = {
        "publish_date": "o.publish_date",
        "closing_date": "o.closing_date",
        "title": "o.title",
        "reference_no": "COALESCE(d.reference_no, '')",
        "abstract_text": "COALESCE(d.abstract_text, '')",
        "budget": "COALESCE(d.budget, '')",
        "procure_mode": "COALESCE(d.procure_mode, '')",
        "aod": "COALESCE(d.aod, '')",
        "client": "COALESCE(d.client, '')",
        "contact_person": "COALESCE(d.contact_person, '')",
    }

    sort_expr = sortable_columns.get(sort, "o.publish_date")
    dir_keyword = "ASC" if direction == "asc" else "DESC"

    # Build base query: ALL rows from pg_oppor with LEFT JOIN to get details if available
    base_query = (
        """
        SELECT 
            o.publish_date,
            o.closing_date,
            o.title,
            COALESCE(d.reference_no, '') as reference_no,
            COALESCE(d.abstract_text, '') as abstract_text,
            COALESCE(d.budget, '') as budget,
            COALESCE(d.procure_mode, '') as procure_mode,
            COALESCE(d.aod, '') as aod,
            COALESCE(d.client, '') as client,
            COALESCE(d.contact_person, '') as contact_person,
            o.url as bid_url
        FROM pg_oppor o
        LEFT JOIN oppor_dtl d ON d.oppor_id = o.id
        """
    )

    params = []
    where_clauses = []
    if q:
        like = f"%{q}%"
        # Search across relevant columns (including NULL-safe search)
        where_clauses.append(
            "(o.publish_date ILIKE %s OR o.closing_date ILIKE %s OR o.title ILIKE %s "
            "OR COALESCE(d.reference_no, '') ILIKE %s OR COALESCE(d.abstract_text, '') ILIKE %s OR COALESCE(d.budget, '') ILIKE %s "
            "OR COALESCE(d.procure_mode, '') ILIKE %s OR COALESCE(d.aod, '') ILIKE %s OR COALESCE(d.client, '') ILIKE %s OR COALESCE(d.contact_person, '') ILIKE %s)"
        )
        params.extend([like] * 10)

    # Date range filter on publish_date (inclusive) with robust string parsing
    # Handle 'DD/MM/YYYY' and 'YYYY-MM-DD' safely to avoid datestyle issues
    date_expr = (
        "CASE "
        "WHEN o.publish_date ~ '^[0-9]{2}/[0-9]{2}/[0-9]{4}$' THEN to_date(o.publish_date, 'DD/MM/YYYY') "
        "WHEN o.publish_date ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN to_date(o.publish_date, 'YYYY-MM-DD') "
        "ELSE NULL END"
    )
    if from_date and to_date:
        where_clauses.append(f"(({date_expr}) BETWEEN %s AND %s)")
        params.extend([from_date, to_date])
    elif from_date:
        where_clauses.append(f"(({date_expr}) >= %s)")
        params.append(from_date)
    elif to_date:
        where_clauses.append(f"(({date_expr}) <= %s)")
        params.append(to_date)

    # Primary ORDER BY is the selected sort, with tiebreaker on id for stability
    order_clause = f" ORDER BY {sort_expr} {dir_keyword} NULLS LAST, o.id DESC"

    if where_clauses:
        base_query += " WHERE " + " AND ".join(where_clauses)
    base_query += order_clause

    # Get paginated data
    rows, total_count, total_pages = get_paginated_data(base_query, params, page, per_page)

    # Calculate pagination info
    start_item = (page - 1) * per_page + 1
    end_item = min(page * per_page, total_count)

    return render_template("all_opportunities.html", 
                         rows=rows, 
                         q=q, 
                         page=page, 
                         per_page=per_page,
                         total_count=total_count,
                         total_pages=total_pages,
                         start_item=start_item,
                         end_item=end_item,
                         sort=sort,
                         direction=direction,
                         from_date=from_date_str,
                         to_date=to_date_str)


def _run_refresh_sequence():
    """Run auto_app.py then detail_scraper.py sequentially in the background."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    env = os.environ.copy()
    # Ensure using same interpreter
    python_exe = sys.executable or "python"
    try:
        subprocess.run([python_exe, os.path.join(base_dir, "auto_app.py")], cwd=base_dir, env=env, check=False)
    except Exception:
        pass
    try:
        subprocess.run([python_exe, os.path.join(base_dir, "detail_scraper.py")], cwd=base_dir, env=env, check=False)
    except Exception:
        pass


@app.route("/refresh", methods=["POST"])
def refresh():
    # Start a daemon thread so request returns immediately
    t = threading.Thread(target=_run_refresh_sequence, daemon=True)
    t.start()
    return jsonify({"status": "started"})


if __name__ == "__main__":
    # Run Flask app
    app.run(host="0.0.0.0", port=5000, debug=True)


