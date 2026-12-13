# Render Deployment Guardrails

Production runs on **Render** (Linux, case-sensitive filesystem, ephemeral disk, reverse proxy) via `build.sh` with `DJANGO_SETTINGS_MODULE=config.settings.production` and **Neon Postgres**.

Consult this before modifying `config/settings/*`, `build.sh`, `requirements*.txt`, `INSTALLED_APPS`, static/Tailwind assets, storage backends, or migrations.

## What breaks in Render production (and why)

### 1. `INSTALLED_APPS` order: `django.contrib.staticfiles` must precede `cloudinary_storage`
- **Rule:** Keep `"django.contrib.staticfiles"` above `"cloudinary_storage"` in `config/settings/base.py`.
- **Why:** `django-cloudinary-storage` overrides the `collectstatic` management command and skips `copy_file()` unless `--upload-unhashed-files` or `StaticCloudinaryStorage` is active. Cloudinary is used only for media/private documents; WhiteNoise serves static files. Reversing the order causes `collectstatic` to skip copying files and fail post-processing.

### 2. WhiteNoise manifest storage & missing third-party sourcemaps
- **Rule:** Keep `STORAGES["staticfiles"]["BACKEND"]` (and `STATICFILES_STORAGE`) set to `"config.utils.storage.IgnoreMissingSourceMapStorage"` in `config/settings/production.py`.
- **Why:** `django-jazzmin` ships minified vendor CSS/JS (`adminlte.min.css`, `bootstrap.bundle.min.js`) with `sourceMappingURL` comments pointing to `.map` files that are not packaged. Stock `CompressedManifestStaticFilesStorage` fails `collectstatic` with `MissingFileError`.
- **Asset check:** Real CSS `url(...)` and `@import` references remain strictly validated. Any broken relative path in CSS (or any newly added third-party static package with missing assets) will fail the Render build.

### 3. `build.sh`, Tailwind, and Linux case sensitivity
- **Pipeline:** `build.sh` runs `pip install` -> `tailwind install` -> `tailwind build` -> `collectstatic --no-input --clear` -> `migrate` under `config.settings.production`.
- **Case sensitivity:** Local Windows dev is case-insensitive; Render (Linux) is case-sensitive. Match exact filename casing in `{% static %}`, `{% include %}`, CSS `url(...)`, and Python imports.
- **`--clear`:** `STATIC_ROOT` is wiped every build; only files discovered by staticfiles finders survive.

### 4. Fail-fast environment variables (`_required_env`)
- **Rule:** Never add a new `_required_env(...)` call in `config/settings/production.py` before the variable exists in Render's Environment settings.
- **Why:** `build.sh` imports `config.settings.production` during `tailwind`, `collectstatic`, and `migrate`. A missing required env var aborts the build immediately with `ImproperlyConfigured`.
- **Hosts/CSRF:** `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` reject `*` wildcards in production.

### 5. Neon Postgres pooling & zero-downtime migrations
- **Pooling:** Keep `DISABLE_SERVER_SIDE_CURSORS = True` and `CONN_MAX_AGE = 0` when `DATABASE_URL` uses Neon's `-pooler` host. Enabling server-side cursors or long-lived connections through PgBouncer transaction pooling causes runtime DB errors.
- **Migrations:** `build.sh` runs `python manage.py migrate` against production before the new web process takes traffic. Keep migrations backward-compatible with the currently running release (add columns/tables before removing old ones) and keep `makemigrations --check --dry-run` clean.

### 6. Ephemeral disk & private PII storage
- **Rule:** Store user uploads in `default` (`MediaCloudinaryStorage`) and identity/license documents in `private_documents` (`PrivateCloudinaryStorage`). Files written to local disk (`MEDIA_ROOT` / `PRIVATE_MEDIA_ROOT`) are lost on redeploy or restart.

### 7. Reverse proxy, HTTPS & Redis cache fallback
- **Proxy/HTTPS:** Render terminates TLS at the proxy (`SECURE_PROXY_SSL_HEADER`, `USE_X_FORWARDED_HOST`, `TRUSTED_PROXY_COUNT=1`, `SECURE_SSL_REDIRECT=True`). Changing proxy hop count or cookie flags affects IP rate-limiting and CSRF/session cookies.
- **Cache:** `CACHES["default"]` uses Redis only when `REDIS_URL` is set, otherwise `LocMemCache` (per-worker, non-shared) with DB-backed sessions.

## Required verification before pushing deploy-sensitive changes

Run both checks and confirm they pass:

```bash
python manage.py test config.tests.test_settings --settings=config.settings.test
python manage.py makemigrations --check --dry-run --settings=config.settings.test
```

`config.tests.test_settings` enforces `INSTALLED_APPS` order, `build.sh` flags, Neon pooling settings, fail-fast env vars, and runs an end-to-end `collectstatic --no-input --clear` with `IgnoreMissingSourceMapStorage`.
