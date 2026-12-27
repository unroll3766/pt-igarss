"""Module registry for tree generator modules (PDAL-inspired stage factory).

Generator modules register their implementation class under a name at import
time; the framework instantiates generators by name, so pipelines stay
agnostic to which external generator a user plugs in.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from pt_igarss.generators.base import TreeGenerator

_GENERATORS: dict[str, type] = {}


def register_generator(name: str | None = None) -> Callable[[type], type]:
    """Class decorator registering a TreeGenerator implementation.

    The registry key is `name`, or the class's `name` attribute when omitted.
    Duplicate keys raise ValueError.
    """

    def decorator(cls: type) -> type:
        key = name or getattr(cls, "name", None)
        if not key:
            raise ValueError(
                f"cannot register {cls.__name__}: no name argument and no `name` attribute"
            )
        if key in _GENERATORS:
            raise ValueError(f"generator {key!r} is already registered")
        _GENERATORS[key] = cls
        return cls

    return decorator


def get_generator_class(name: str) -> type:
    """Return the registered class for `name`.

    Raises KeyError listing the registered names when `name` is unknown.
    """
    try:
        return _GENERATORS[name]
    except KeyError:
        available = ", ".join(sorted(_GENERATORS)) or "none"
        raise KeyError(f"unknown generator {name!r}; registered: {available}") from None


def create_generator(name: str, **kwargs: Any) -> TreeGenerator:
    """Instantiate the registered generator `name` with keyword arguments."""
    return get_generator_class(name)(**kwargs)


def list_generators() -> list[str]:
    """Return the sorted names of all registered generators."""
    return sorted(_GENERATORS)
