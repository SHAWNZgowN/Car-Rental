"""Gunicorn configuration tuned for Render Free Tier (512 MB RAM / 0.1 vCPU)."""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
worker_class = "gthread"

_has_redis = bool(os.environ.get("REDIS_URL", "").strip())
workers = int(os.environ.get("WEB_CONCURRENCY", "2" if _has_redis else "1"))
threads = int(os.environ.get("GUNICORN_THREADS", "4" if workers > 1 else "6"))
preload_app = workers > 1

max_requests = 1000
max_requests_jitter = 100
timeout = 30
graceful_timeout = 20
keepalive = 5
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "warning")

_SHM_DIR = "/dev/shm"  # noqa: S108
if os.path.isdir(_SHM_DIR) and os.access(_SHM_DIR, os.W_OK):
    worker_tmp_dir = _SHM_DIR
