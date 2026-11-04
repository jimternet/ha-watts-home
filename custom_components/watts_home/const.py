"""Home Assistant constants for Watts Home."""

from datetime import timedelta

DOMAIN = "watts_home"
CONF_TOKEN = "token"
CONF_REDIRECT_URL = "redirect_url"

# The app polls every 30 s. 60 s keeps cloud load polite for a POC.
UPDATE_INTERVAL = timedelta(seconds=60)
