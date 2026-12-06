from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import get_settings

# In-memory counters are per process. With several API instances use a shared store
# (storage_uri="redis://...") or enforce limits at the edge.
limiter = Limiter(
    key_func=get_remote_address,
    enabled=get_settings().rate_limit_enabled,
    storage_uri="memory://",
)

AUTH_LIMIT = "10/minute"
BOOKING_LIMIT = "60/minute"
