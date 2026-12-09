#!/usr/bin/env bash
# Build script for Render deployment

set -o errexit  # Exit on error

# Run management commands under production settings unless overridden
export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-config.settings.production}"

# Install dependencies
pip install -r requirements.txt

# Collect static files
# First build Tailwind CSS so the latest compiled styles.css is ready to be collected
python manage.py tailwind install
python manage.py tailwind build
python manage.py collectstatic --no-input --clear --upload-unhashed-files

# Run database migrations
python manage.py migrate
