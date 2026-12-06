"""Strict reading of the arguments the model gives a tool (control A1)."""

from collections.abc import Mapping
from enum import StrEnum

from fleet.agent.domain import InvalidToolArguments


def reject_unknown(arguments: Mapping[str, object], allowed: frozenset[str]) -> None:
    unknown = sorted(set(arguments) - allowed)
    if unknown:
        raise InvalidToolArguments(f"unexpected arguments: {', '.join(unknown)}")


def integer_in_range(arguments: Mapping[str, object], name: str, low: int, high: int) -> int:
    value = arguments.get(name)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise InvalidToolArguments(f"{name} must be an integer between {low} and {high}")
    return value


def _rejection(name: str, choices: type[StrEnum]) -> InvalidToolArguments:
    allowed = ", ".join(choice.value for choice in choices)
    return InvalidToolArguments(f"{name} must be one of: {allowed}")


def optional_choice[E: StrEnum](
    arguments: Mapping[str, object], name: str, choices: type[E]
) -> E | None:
    value = arguments.get(name)
    if value is None:
        return None
    if isinstance(value, str) and value in {choice.value for choice in choices}:
        return choices(value)
    raise _rejection(name, choices)


def required_text(arguments: Mapping[str, object], name: str) -> str:
    value = arguments.get(name)
    if not isinstance(value, str):
        raise InvalidToolArguments(f"{name} must be a text")
    return value
