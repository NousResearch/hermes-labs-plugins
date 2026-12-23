"""The plugin folder is itself a package; collect it as a plain directory so pytest does not import it on its own."""
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


class _RootIsNotATestPackage:
    @pytest.hookimpl(tryfirst=True)
    def pytest_collect_directory(self, path, parent):
        return pytest.Dir.from_parent(parent, path=path) if Path(path).resolve() == _ROOT else None


def pytest_configure(config):
    config.pluginmanager.register(_RootIsNotATestPackage(), "market-desk-root-as-dir")
