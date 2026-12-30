"""Home Assistant constants for Watts Home."""

from datetime import timedelta

DOMAIN = "watts_home"
CONF_TOKEN = "token"
CONF_REDIRECT_URL = "redirect_url"
CONF_SCAN_INTERVAL = "scan_interval"

# Matches the Watts app's home screen (120 s). The user can pick 60–600 s in the options.
DEFAULT_SCAN_INTERVAL = 120
MIN_SCAN_INTERVAL = 60
MAX_SCAN_INTERVAL = 600

# After a command, poll this often for a while, so changes show up quickly. 30 s is what the Watts app
# uses while a device screen is open.
ACTIVE_SCAN_INTERVAL = timedelta(seconds=30)
ACTIVE_PERIOD = timedelta(minutes=5)

# After failures the poll interval doubles up to this, or longer if the server asks (Retry-After).
MAX_BACKOFF = timedelta(minutes=15)
MAX_RETRY_AFTER = timedelta(hours=1)
