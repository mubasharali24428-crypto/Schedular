#!/usr/bin/env python
"""Django entrypoint (A1 S1 scaffold).

Defaults to config.settings_dev (DEBUG on) so local work needs no environment. The server
that serves traffic is `gunicorn config.wsgi`, which loads the production-safe
config.settings; an explicit DJANGO_DEBUG=0 in the environment overrides this default.
"""
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_dev")
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
