class StarNetError(Exception):
    """Base error shown to CLI/API users without a traceback."""


class ScenarioValidationError(StarNetError):
    """A scenario does not conform to its schema or semantic constraints."""
