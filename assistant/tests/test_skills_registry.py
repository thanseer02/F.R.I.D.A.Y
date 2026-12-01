from __future__ import annotations

from friday.core.skills.registry import SkillRegistry


def test_skills_registry_discovers_builtin_skills() -> None:
    registry = SkillRegistry()
    registry.discover()
    names = {skill.name for skill in registry.list_skills()}
    assert {"memory", "system_health", "workspace", "git"}.issubset(names)


def test_normal_chat_does_not_trigger_skills() -> None:
    registry = SkillRegistry()
    registry.discover()
    for msg in [
        "hello friday",
        "tell me a joke about cats",
        "what is the capital of France?",
        "thanks!",
    ]:
        assert registry.match(msg) is None
