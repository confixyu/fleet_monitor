"""Smoke test: every module exposes the Clean Architecture layers and its composition root."""

import importlib

import pytest

MODULES = ("ingestion", "processor", "fleet_api", "agent")
LAYERS = ("domain", "application", "infrastructure", "interfaces", "bootstrap")


@pytest.mark.unit
@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize("layer", LAYERS)
def test_module_exposes_layer(module: str, layer: str) -> None:
    assert importlib.import_module(f"fleet.{module}.{layer}") is not None
