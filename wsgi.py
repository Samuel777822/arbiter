"""Entry point for production (gunicorn wsgi:app) and for running locally (python wsgi.py)."""
import os

from arbiter import create_app
from arbiter.db import init_db

init_db()
app = create_app()

if os.getenv("ARBITER_ROLE", "web") == "all":            # one container: the worker runs inside the website's process
    import worker
    worker.start_in_background()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "8800")), debug=os.getenv("FLASK_DEBUG") == "1")
