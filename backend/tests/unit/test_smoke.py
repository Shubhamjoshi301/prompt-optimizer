import importlib

import pytest

import optimizer

LAYERS = ["domain", "application", "adapters", "entrypoints"]


def test_package_version() -> None:
    assert optimizer.__version__ == "0.1.0"


@pytest.mark.parametrize("layer", LAYERS)
def test_layer_imports(layer: str) -> None:
    importlib.import_module(f"optimizer.{layer}")
