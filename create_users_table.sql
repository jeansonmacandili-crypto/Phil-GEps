-- Create the pg_users table for PhilGEPS application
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

-- Create index on username and email for faster lookups
CREATE INDEX IF NOT EXISTS idx_pg_users_username ON pg_users(username);
CREATE INDEX IF NOT EXISTS idx_pg_users_email ON pg_users(email);

-- Add comments to the table
COMMENT ON TABLE pg_users IS 'User accounts for PhilGEPS application';
COMMENT ON COLUMN pg_users.role IS 'User role: user, admin, etc.';
COMMENT ON COLUMN pg_users.password IS 'Hashed password using Werkzeug security';
