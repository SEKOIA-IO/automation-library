from datetime import UTC, datetime, timedelta

import requests
from requests.auth import AuthBase
from requests_ratelimiter import LimiterAdapter

from .retry import Retry


class MicrosoftDefenderCredentials:
    """Represent cached OAuth credentials for Microsoft Graph."""

    token_type: str
    access_token: str
    expires_at: datetime

    @property
    def authorization(self) -> str:
        """Return the Authorization header value for the current token."""

        return f"{self.token_type.title()} {self.access_token}"


class GraphApiAuthentication(AuthBase):
    """Provide request authentication with Azure AD client credentials."""

    def __init__(self, app_id: str, app_secret: str, tenant_id: str, ratelimit_per_minute: int):
        """Store credentials and prepare an internal rate-limited HTTP session."""

        self.__app_id = app_id
        self.__app_secret = app_secret
        self.__tenant_id = tenant_id

        self.__api_credentials: MicrosoftDefenderCredentials | None = None

        self.__http_session = requests.Session()
        self.__http_session.mount(
            "https://",
            LimiterAdapter(
                per_minute=ratelimit_per_minute,
                max_retries=Retry(
                    total=5,
                    allowed_methods=frozenset({"POST"}),
                    status_forcelist=[429, 500, 502, 503, 504],
                    raise_on_status=False,
                    backoff_factor=1,
                ),
            ),
        )

    def get_credentials(self) -> MicrosoftDefenderCredentials:
        """Return a valid access token, refreshing it when near expiration."""

        current_dt = datetime.now(UTC)

        if self.__api_credentials is None or current_dt + timedelta(seconds=300) >= self.__api_credentials.expires_at:
            # https://learn.microsoft.com/en-us/graph/auth-v2-service?tabs=http#token-request
            url = f"https://login.microsoftonline.com/{self.__tenant_id}/oauth2/v2.0/token"
            body = {
                "scope": "https://graph.microsoft.com/.default",
                "client_id": self.__app_id,
                "client_secret": self.__app_secret,
                "grant_type": "client_credentials",
            }

            try:
                response = self.__http_session.post(url, data=body, timeout=(10, 30))
                response.raise_for_status()
                api_credentials: dict = response.json()
            except requests.RequestException as exc:
                # The Graph operation has not been submitted yet.
                exc.authentication_endpoint = True
                raise

            credentials = MicrosoftDefenderCredentials()

            credentials.token_type = api_credentials["token_type"]
            credentials.access_token = api_credentials["access_token"]
            credentials.expires_at = current_dt + timedelta(seconds=int(api_credentials["expires_in"]))

            self.__api_credentials = credentials

        return self.__api_credentials

    def __call__(self, request):
        """Attach a bearer token to an outgoing HTTP request."""

        request.headers["Authorization"] = self.get_credentials().authorization
        return request
