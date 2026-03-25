"""Shared utility functions for all Django apps."""
import uuid


def generate_uuid():
    """Generate a UUID string. Used as default for CharField primary keys."""
    return str(uuid.uuid4())


def format_dt(dt):
    """Format a datetime for JSON API responses. Returns None if dt is None."""
    if dt is None:
        return None
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')

