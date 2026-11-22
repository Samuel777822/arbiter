"""Entry point for production (gunicorn wsgi:app) and for running locally (python wsgi.py)."""
import os

from arbiter import create_app
from arbiter.db import init_db

init_db()
app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "8800")), debug=os.getenv("FLASK_DEBUG") == "1")
