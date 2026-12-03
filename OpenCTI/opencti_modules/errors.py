class ArgumentError(Exception):
    """Invalid action argument, raised before any call to OpenCTI."""


class ConfigurationError(Exception):
    """Invalid module configuration (raised while building the pycti client)."""
