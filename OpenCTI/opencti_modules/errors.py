class ArgumentError(Exception):
    """Invalid action argument, raised before any call to OpenCTI."""


class ConfigurationError(Exception):
    """Invalid module configuration (raised while building the pycti client)."""


class OpenCTIHTTPError(ValueError):
    """Non-200 answer of the platform, with its status code (pycti raises ValueError(text) and drops the status).

    A ValueError like pycti's, so that any caller expecting pycti's error keeps working.
    """

    def __init__(self, status_code: int, text: str) -> None:
        super().__init__(text)
        self.status_code = status_code
        self.text = text
