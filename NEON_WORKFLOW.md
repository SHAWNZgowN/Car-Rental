# Neon Development Workflow

This document outlines the "Sideways Pull" workflow for safe and cost-effective development.

## Core Principle

**Master Branch** = **Neon Main DB** (Production)
**Feature Branch** = **Local DB** (Development)

---

## Phase 1: Local Development (The "Free" Zone)

*Do this for 90% of your work.*

1. **Checkout Feature Branch:** `git checkout -b feature/amazing-feature`
2. **Ensure Local DB is Active:** Check your `.env` to make sure `DATABASE_URL` points to `localhost`.
3. **Code & Migrate:**

    ```bash
    python manage.py makemigrations
    python manage.py migrate
    ```

4. **Test:** Run your tests and verify features locally.

---

## Phase 2: The "Neon Branch" Test (Staging)

*Do this only when you are ready to merge.*

1. **Create Neon Branch:**
    - Go to Neon Console.
    - Create a branch from `main` (e.g., `feature/amazing-feature`).
    - Copy the connection string.
2. **Connect Local App:**
    - Update `.env` with the **Neon Branch** connection string.
3. **Test Migrations:**

    ```bash
    python manage.py migrate
    ```

    *If this fails, you have a conflict! Fix it here before touching Production.*
4. **Final Verification:** Click through the app to ensure everything works with "real" data.

---

## Phase 3: Deployment (Production)

*Do this after Phase 2 passes.*

1. **Merge Code:**
    - Merge your Git branch into `master`.
2. **Connect to Main:**
    - Update `.env` to point back to **Neon Main**.
3. **Migrate Production:**

    ```bash
    python manage.py migrate
    ```

    *Since Phase 2 passed, this is guaranteed to work.*

---

## Cheat Sheet

| Environment | Database | Connection String | When to use? |
| :--- | :--- | :--- | :--- |
| **Local** | Local Postgres | `postgres://shawn:151815@localhost...` | Daily coding |
| **Staging** | Neon Branch | `postgres://...-branch-xyz...` | Pre-merge testing |
| **Prod** | Neon Main | `postgres://...-main-xyz...` | Live site |
