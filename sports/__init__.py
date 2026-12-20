"""Only reviewed in-tree modules can supply executable sport rules."""

from importlib import import_module

DEFAULT = "quadball"
PROFILES = {
    "hockey": ("sports.hockey.analysis", "Hockey"),
    "soccer": ("sports.soccer.analysis", "Soccer"),
    "ultimate": ("sports.ultimate.analysis", "Ultimate"),
}


def custom_analysis(key, definition):
    # Neither a module path nor a class name can come from a definition or journal.
    module, name = PROFILES[key]
    try:
        implementation = getattr(import_module(module), name)
    except (ImportError, AttributeError) as exc:
        raise ValueError(f"This kit is missing the {key} calculations.") from exc
    return implementation(definition)


def default_sport():
    from . import quadball

    return quadball
