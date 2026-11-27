#!/bin/sh
# How the container starts. Files that must last are in the database; /tmp only holds a cache of teams' code.
set -e
case "${ARBITER_ROLE:-all}" in
  worker)
    exec python worker.py ;;
  web)
    exec gunicorn wsgi:app --bind "0.0.0.0:${PORT:-8080}" --workers 2 --threads 4 --timeout 60 ;;
  *)
    # One web process (so the worker threads inside it start once) with 8 threads for pages.
    exec gunicorn wsgi:app --bind "0.0.0.0:${PORT:-8080}" --workers 1 --threads 8 --timeout 120 ;;
esac
