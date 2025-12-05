# Neon Database Migration Guide

This guide explains how to move your local PostgreSQL data to your new Neon production database.

## Prerequisites

- You have your **Neon Direct Connection String** (from the Setup Guide).
- You have `pg_dump` and `psql` installed on your machine.

## Step 1: Dump Local Database

Open your terminal in the project root and run this command to export your local data to a file.

*Replace `car_rental_db` with your actual local database name if it's different.*

```powershell
# Windows PowerShell
pg_dump -h localhost -U shawn -d car_rental_db -F c -b -v -f local_backup.dump
```

*Note: You might be prompted for your local password (`151815`).*

## Step 2: Restore to Neon

Now, push this data to Neon using the connection string.

*Replace `postgres://...` with your **Neon Direct Connection String**.*

```powershell
pg_restore -d "postgres://user:pass@ep-xyz.region.neon.tech/neondb?sslmode=require" -v --no-owner --no-acl --clean --if-exists local_backup.dump
```

**Flags Explained:**

- `--no-owner`: Skips setting ownership (Neon users are different from local).
- `--no-acl`: Skips setting privileges.
- `--clean --if-exists`: Drops existing objects in Neon before creating new ones (ensures a fresh start).

## Step 3: Update Django Configuration

1. Open your `.env` file.
2. Comment out your local `DATABASE_URL` (if present) or just add the new one.
3. Add your **Neon Pooled Connection String**:

```ini
DATABASE_URL="postgres://user:pass@ep-xyz.region.neon.tech/neondb?sslmode=require"
```

## Step 4: Verify

Run the application locally, but connected to Neon:

```powershell
python manage.py runserver
```

Go to your admin panel and check if your users and bookings are there.
