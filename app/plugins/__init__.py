"""Findet alle Plugins in diesem Paket automatisch."""
import importlib
import logging
import pkgutil

from .base import ConnectionPlugin

log = logging.getLogger(__name__)
REGISTRY: dict[str, type[ConnectionPlugin]] = {}


def load_plugins() -> dict[str, type[ConnectionPlugin]]:
    """Alle Module des Pakets laden und ihre Plugin-Klassen in REGISTRY eintragen."""
    for mod in pkgutil.iter_modules(__path__):
        if mod.name == "base":
            continue
        try:
            module = importlib.import_module(f"{__name__}.{mod.name}")
        except Exception as e:  # ein kaputtes Plugin soll den Rest nicht stoppen
            log.error("Plugin %s konnte nicht geladen werden: %s", mod.name, e)
            continue
        for obj in vars(module).values():
            if isinstance(obj, type) and issubclass(obj, ConnectionPlugin) and obj is not ConnectionPlugin and obj.type_id:
                REGISTRY[obj.type_id] = obj
    log.info("Plugins geladen: %s", ", ".join(sorted(REGISTRY)))
    return REGISTRY
