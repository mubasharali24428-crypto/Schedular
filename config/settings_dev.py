"""Development and test posture: DEBUG on unless the environment says otherwise.

config.settings is production-safe by default (DEBUG off, login gate on, a real
DJANGO_SECRET_KEY required), and `gunicorn config.wsgi` loads it. manage.py and pytest load
this module instead, so local work needs no environment. An explicit DJANGO_DEBUG=0 still
wins, which is how the deploy scripts and the prod-profile tests get the production posture.
"""
import os

os.environ.setdefault("DJANGO_DEBUG", "1")

from config.settings import *  # noqa: E402,F401,F403
