"""Skills registry with module auto-discovery in core/skills/ and plugins/skills/."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import importlib
import inspect
import pkgutil
from typing import Any

from friday.interfaces.tool import RiskLevel, ToolResult


class Skill(ABC):
    """Base class for auto-discovered rule-based skills."""

    @property
    @abstractmethod
    def name(self) -> str:
        ...

    @property
    @abstractmethod
    def triggers(self) -> tuple[str, ...]:
        ...

    @property
    def risk_level(self) -> RiskLevel:
        return "read"

    def matches(self, user_text: str) -> dict[str, Any] | None:
        """Return extracted args dict if ``user_text`` triggers this skill, else None."""
        low = " ".join(user_text.strip().lower().split())
        if not low:
            return None
        for trig in self.triggers:
            t_low = trig.lower()
            if low == t_low or low.startswith(f"{t_low} "):
                return {"text": user_text.strip()}
        return None

    @abstractmethod
    async def run(self, args: dict[str, Any]) -> ToolResult:
        ...


@dataclass(frozen=True, slots=True)
class SkillMatch:
    """Matched skill and extracted arguments."""

    skill: Skill
    args: dict[str, Any]


class SkillRegistry:
    """Auto-discovers Skill subclasses in `friday.core.skills` and `friday.plugins.skills`."""

    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}

    def register(self, skill: Skill) -> None:
        self._skills[skill.name] = skill

    def get(self, name: str) -> Skill | None:
        return self._skills.get(name)

    def list_skills(self) -> list[Skill]:
        return list(self._skills.values())

    def discover(self, *package_names: str, context: dict[str, Any] | None = None) -> int:
        """Auto-discover Skill subclasses from the given packages."""
        targets = package_names or ("friday.core.skills", "friday.plugins.skills")
        ctx = context or {}
        loaded = 0
        for pkg_name in targets:
            try:
                pkg = importlib.import_module(pkg_name)
            except ImportError:
                continue
            pkg_path = getattr(pkg, "__path__", None)
            if pkg_path is None:
                continue
            for mod_info in pkgutil.iter_modules(pkg_path):
                if mod_info.name.startswith("_") or mod_info.name == "registry":
                    continue
                mod = importlib.import_module(f"{pkg_name}.{mod_info.name}")
                for _, obj in inspect.getmembers(mod, inspect.isclass):
                    if issubclass(obj, Skill) and obj is not Skill and not inspect.isabstract(obj):
                        inst = self._instantiate(obj, ctx)
                        self.register(inst)
                        loaded += 1
        return loaded

    @staticmethod
    def _instantiate(cls: type[Skill], ctx: dict[str, Any]) -> Skill:
        sig = inspect.signature(cls.__init__)
        kwargs: dict[str, Any] = {}
        for pname, param in sig.parameters.items():
            if pname == "self":
                continue
            if pname in ctx:
                kwargs[pname] = ctx[pname]
        return cls(**kwargs)

    def match(self, user_text: str) -> SkillMatch | None:
        for skill in self._skills.values():
            args = skill.matches(user_text)
            if args is not None:
                return SkillMatch(skill=skill, args=args)
        return None
