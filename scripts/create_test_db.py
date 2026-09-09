"""
Creates a test database and copies data from production database.
"""

import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

# Database credentials
DB_USER = "shawn"
DB_PASSWORD = "151815"
DB_HOST = "localhost"
DB_PORT = "5432"
SOURCE_DB = "car_rental_db"
TARGET_DB = "car_rental_db_test"

print("=" * 70)
print("TEST DATABASE SETUP")
print("=" * 70)

# Connect to PostgreSQL server (not to a specific database)
print("\n[1/4] Connecting to PostgreSQL server...")
try:
    conn = psycopg2.connect(
        user=DB_USER,
        password=DB_PASSWORD,
        host=DB_HOST,
        port=DB_PORT,
        database="postgres",  # Connect to default postgres database
    )
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    cursor = conn.cursor()
    print("✅ Connected")
except Exception as e:
    print(f"❌ Connection failed: {e}")
    exit(1)

# Drop test database if exists
print("\n[2/4] Dropping existing test database (if any)...")
try:
    cursor.execute(f"DROP DATABASE IF EXISTS {TARGET_DB};")
    print(f"✅ Dropped {TARGET_DB} (if existed)")
except Exception as e:
    print(f"❌ Failed to drop: {e}")

# Create new test database as copy of production
print("\n[3/4] Creating test database from production...")
try:
    cursor.execute(
        f"CREATE DATABASE {TARGET_DB} WITH TEMPLATE {SOURCE_DB} OWNER {DB_USER};"
    )
    print(f"✅ Created {TARGET_DB} as copy of {SOURCE_DB}")
except Exception as e:
    print(f"❌ Failed to create: {e}")
    print(f"   Note: Make sure no active connections to {SOURCE_DB}")
    exit(1)

# Verify test database exists
print("\n[4/4] Verifying test database...")
try:
    cursor.execute(f"SELECT datname FROM pg_database WHERE datname = '{TARGET_DB}';")
    result = cursor.fetchone()
    if result:
        print(f"✅ Test database verified: {result[0]}")
    else:
        print("❌ Test database not found")
        exit(1)
except Exception as e:
    print(f"❌ Verification failed: {e}")
    exit(1)

# Close connection
cursor.close()
conn.close()

print("\n" + "=" * 70)
print("✅ TEST DATABASE READY")
print("=" * 70)
print(f"\nYou can now run migrations on {TARGET_DB} using:")
print("  python manage.py migrate --settings=config.settings.test")
print("=" * 70)
