import importlib

import pytest


@pytest.mark.parametrize("module", ["core", "sizing", "mcp_servers.broker"])
def test_packages_import(module: str) -> None:
    importlib.import_module(module)
