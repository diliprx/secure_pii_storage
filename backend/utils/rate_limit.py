"""
Shared SlowAPI limiter instance.
Lives in its own module so route modules can decorate endpoints without
importing main.py (which would create a circular import).
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)
