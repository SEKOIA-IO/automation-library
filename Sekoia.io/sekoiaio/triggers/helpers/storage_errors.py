import botocore.exceptions

_TRANSIENT_STORAGE_ERROR_CODES = {"SlowDown", "Throttling", "ThrottlingException", "RequestTimeout"}


def is_transient_storage_error(exc: BaseException | None) -> bool:
    # smart_open wraps the S3 ClientError in a ValueError or an OSError: walk the cause chain
    while exc is not None:
        if isinstance(exc, (botocore.exceptions.ConnectionError, botocore.exceptions.HTTPClientError)):
            return True
        if isinstance(exc, botocore.exceptions.ClientError):
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") or 0
            return status >= 500 or exc.response.get("Error", {}).get("Code") in _TRANSIENT_STORAGE_ERROR_CODES
        exc = exc.__cause__
    return False
