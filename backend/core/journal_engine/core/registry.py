from typing import Dict, List, Type
from journal_engine.core.models import Checker


class CheckerRegistry:
    _registry: Dict[str, Type[Checker]] = {}

    @classmethod
    def register(cls, name: str):
        """Decorator to register a Checker class."""
        def decorator(subclass: Type[Checker]):
            cls._registry[name] = subclass
            return subclass
        return decorator

    @classmethod
    def get_checker(cls, name: str) -> Type[Checker]:
        if name not in cls._registry:
            raise ValueError(f"Checker '{name}' is not registered.")
        return cls._registry[name]

    @classmethod
    def list_checkers(cls) -> List[str]:
        return list(cls._registry.keys())
