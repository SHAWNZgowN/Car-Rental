"""
Creates a full PostgreSQL database dump using CREATE DATABASE WITH TEMPLATE.
This creates a complete copy of the production database as a backup.
"""

from datetime import datetime

import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

# Database credentials
DB_USER = "shawn"
DB_PASSWORD = "151815"
DB_HOST = "localhost"
DB_PORT = "5432"
SOURCE_DB = "car_rental_db"

# Generate backup database name with timestamp
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
BACKUP_DB = f"car_rental_db_backup_{timestamp}"

print("=" * 70)
print("POSTGRESQL DATABASE BACKUP (Clone Method)")
print("=" * 70)

print("\n[1/3] Connecting to PostgreSQL server...")
try:
    conn = psycopg2.connect(
        user=DB_USER,
        password=DB_PASSWORD,
        host=DB_HOST,
        port=DB_PORT,
        database="postgres",
    )
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    cursor = conn.cursor()
    print("✅ Connected")
except Exception as e:
    print(f"❌ Connection failed: {e}")
    exit(1)

print(f"\n[2/3] Creating backup database: {BACKUP_DB}")
print(f"   Cloning from: {SOURCE_DB}")
try:
    cursor.execute(
        f"CREATE DATABASE {BACKUP_DB} WITH TEMPLATE {SOURCE_DB} OWNER {DB_USER};"
    )
    print("✅ Backup database created")
except Exception as e:
    print(f"❌ Failed to create backup: {e}")
    print(f"   Note: Ensure no active connections to {SOURCE_DB}")
    cursor.close()
    conn.close()
    exit(1)

print("\n[3/3] Verifying backup...")
try:
    cursor.execute(f"SELECT datname FROM pg_database WHERE datname = '{BACKUP_DB}';")
    result = cursor.fetchone()
    if result:
        print(f"✅ Backup verified: {result[0]}")
    else:
        print("❌ Backup verification failed")
        exit(1)
except Exception as e:
    print(f"❌ Verification failed: {e}")
    exit(1)

cursor.close()
conn.close()

print("\n" + "=" * 70)
print("✅ BACKUP COMPLETE")
print("=" * 70)
print(f"\nProduction database: {SOURCE_DB}")
print(f"Backup database:     {BACKUP_DB}")
print("\n✅ You can now proceed with migrations safely.")
print("\nTo restore backup if needed:")
print(f"  1. Drop production: DROP DATABASE {SOURCE_DB};")
print(f"  2. Rename backup:   ALTER DATABASE {BACKUP_DB} RENAME TO {SOURCE_DB};")
print("=" * 70)
