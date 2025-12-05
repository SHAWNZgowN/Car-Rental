# Neon DB Setup Guide

This guide will walk you through setting up your Neon PostgreSQL database for the first time.

## Step 1: Create a Neon Account

1. Go to [https://neon.tech](https://neon.tech).
2. Click **Sign Up** and create an account (you can use GitHub or Google for a quick setup).

## Step 2: Create a Project

1. Once logged in, you will be taken to the Console.
2. Click **"New Project"**.
3. **Name:** `car-rental-prod` (or any name you prefer).
4. **Postgres Version:** Select the latest stable version (e.g., 16 or 15).
5. **Region:** Select a region closest to you (e.g., Singapore `ap-southeast-1` if you are in Asia, or US East if you are in the US).
6. Click **Create Project**.

## Step 3: Get Your Connection String

1. After the project is created, you will see a **Connection Details** panel on the Dashboard.
2. Look for the **Connection String** (it starts with `postgres://...`).
3. **Important:** Ensure the "Pooled connection" checkbox is **checked** if you are using it for the Django App, but for **Migration (pg_restore)**, it is often better to use the **Direct connection** (uncheck "Pooled connection") to avoid transaction mode issues during large restores.
    * *Recommendation:* Copy the **Direct Connection** string for the migration step.
    * *Recommendation:* Copy the **Pooled Connection** string for your `.env` file later.

## Step 4: Verify Connection (Optional)

If you have `psql` installed, you can test the connection immediately:

```bash
psql "your_connection_string_here"
```

If you connect successfully, you are ready to proceed to the Migration Guide.
