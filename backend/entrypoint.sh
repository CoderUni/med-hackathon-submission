#!/bin/sh
set -e

python init_db.py
exec gunicorn --bind 0.0.0.0:5000 --workers 2 --threads 4 wsgi:app
