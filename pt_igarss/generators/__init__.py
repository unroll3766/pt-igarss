"""Tree generator modules.

Importing this package registers the built-in generators. External
user-provided generators register themselves the same way (see
pt_igarss.registry).
"""

from pt_igarss.generators import stub  # noqa: F401  (registers "stub")

try:
    from pt_igarss.generators import lpy_adapter  # noqa: F401  (registers "lpy")
except ImportError as exc:
    # openalea.lpy lives in a dedicated environment (see README); without it
    # the "lpy" generator is unavailable. Do not mask unrelated import errors.
    if exc.name is None or exc.name.split(".")[0] != "openalea":
        raise
