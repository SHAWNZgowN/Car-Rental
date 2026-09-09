"""
Creates a PostgreSQL database backup before running migrations.
"""

import os
import subprocess
from datetime import datetime

# Database credentials
DB_USER = "shawn"
DB_PASSWORD = "151815"
DB_HOST = "localhost"
DB_PORT = "5432"
DB_NAME = "car_rental_db"

# Generate timestamp for backup filename
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup_filename = f"db_backup_{timestamp}.sql"
backup_path = os.path.join(os.path.dirname(__file__), "..", backup_filename)

print("=" * 70)
print("POSTGRESQL DATABASE BACKUP")
print("=" * 70)

print(f"\n[1/2] Creating backup of {DB_NAME}...")
print(f"Backup file: {backup_filename}")

try:
    # Set password environment variable for pg_dump
    env = os.environ.copy()
    env["PGPASSWORD"] = DB_PASSWORD

    # Run pg_dump to create backup
    # Note: This requires pg_dump to be in PATH or provide full path
    result = subprocess.run(
        [
            "pg_dump",
            "-h",
            DB_HOST,
            "-p",
            DB_PORT,
            "-U",
            DB_USER,
            "-d",
            DB_NAME,
            "-F",
            "p",  # Plain text format
            "-f",
            backup_path,
        ],
        env=env,
        capture_output=True,
        text=True,
    )

    if result.returncode == 0:
        # Get file size
        file_size_mb = os.path.getsize(backup_path) / (1024 * 1024)
        print("✅ Backup created successfully")
        print(f"   Size: {file_size_mb:.2f} MB")
        print(f"   Location: {backup_path}")
    else:
        print("❌ Backup failed:")
        print(f"   Error: {result.stderr}")
        exit(1)

except FileNotFoundError:
    print("❌ pg_dump not found in PATH")
    print("   Note: PostgreSQL client tools must be installed")
    print("   Alternative: Use pgAdmin or create backup manually")
    exit(1)
except Exception as e:
    print(f"❌ Unexpected error: {e}")
    exit(1)

print("\n[2/2] Verification...")
if os.path.exists(backup_path):
    print("✅ Backup file verified")
else:
    print("❌ Backup file not found")
    exit(1)

print("\n" + "=" * 70)
print("✅ BACKUP COMPLETE")
print("=" * 70)
print(f"\nBackup saved to: {backup_filename}")
print("You can now proceed with migrations safely.")
print("\nTo restore if needed:")
print(
    f"  psql -U {DB_USER} -h {DB_HOST} -p {DB_PORT} -d {DB_NAME} -f {backup_filename}"
)
print("=" * 70)
