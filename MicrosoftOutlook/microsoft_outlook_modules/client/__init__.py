import requests
from requests_ratelimiter import LimiterAdapter

from .auth import GraphApiAuthentication
from .retry import Retry


class ApiClient(requests.Session):
    """Provide a requests session configured for Microsoft Graph access."""

    def __init__(
        self,
        app_id: str,
        app_secret: str,
        tenant_id: str,
        nb_retries: int = 5,
        ratelimit_per_minute: int = 45,
    ):
        """Initialize authentication, retry behavior, and rate limiting adapters."""

        super().__init__()
        self.auth = GraphApiAuthentication(
            app_id=app_id,
            app_secret=app_secret,
            tenant_id=tenant_id,
            ratelimit_per_minute=ratelimit_per_minute,
        )
        self.mount(
            "https://",
            LimiterAdapter(
                per_minute=ratelimit_per_minute,
                max_retries=Retry(
                    total=nb_retries,
                    raise_on_status=False,
                    backoff_factor=1,
                    status_forcelist=[429, 500, 502, 503, 504],
                    allowed_methods=frozenset({"GET", "HEAD", "OPTIONS"}),
                ),
            ),
        )

    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", (10, 30))
        return super().request(method, url, **kwargs)
