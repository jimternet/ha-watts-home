"""Constants for the Watts Home cloud API.

Values come from the Watts Home 2.2.0 Android app (AppSettings.InitProdSettings,
AuthenticationService) and from the tenant's published OpenID configuration.
"""

TENANT = "wattsb2cap02"
API_APP = "wattsapiresi"
SIGN_IN_POLICY = "B2C_1A_Residential_UnifiedSignUpOrSignIn"

# Public client ID of the Android app. Public clients have no secret; PKCE protects the code exchange.
CLIENT_ID = "4b3a6465-94dd-47c2-976c-18bc29c53c2f"
REDIRECT_URI = f"msal{CLIENT_ID}://auth"

SCOPES = (
    f"https://{TENANT}.onmicrosoft.com/{API_APP}/manage",
    "offline_access",
    "openid",
)

_B2C_BASE = f"https://login.watts.io/{TENANT}.onmicrosoft.com/{SIGN_IN_POLICY.lower()}/oauth2/v2.0"
AUTHORIZE_URL = f"{_B2C_BASE}/authorize"
TOKEN_URL = f"{_B2C_BASE}/token"

API_BASE_URL = "https://home.watts.com/api"
API_VERSION = "2.0"

# The app refreshes its device list every 120 s while it is open (DashboardViewModel) and an
# open device screen every 30 s (PollingTimer).
APP_DASHBOARD_POLLING_SECONDS = 120
APP_DETAIL_POLLING_SECONDS = 30

# Keep in step with manifest.json (a test checks). Identifies this client honestly to Watts.
VERSION = "0.2.1"
USER_AGENT = f"ha-watts-home/{VERSION} (+https://github.com/jimternet/ha-watts-home)"
