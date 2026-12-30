"""Session-scoped fixture generation shared by every test module."""

import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_generator():
    spec = importlib.util.spec_from_file_location(
        "gen_fixtures", PROJECT_ROOT / "scripts" / "gen_fixtures.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gen_fixtures = _load_generator()


def _digests(directory: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.glob("*.mid"))
    }


@pytest.fixture(scope="session")
def fixtures_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Generate all fixtures once and verify count and byte-level determinism."""
    first = tmp_path_factory.mktemp("fixtures") / "run1"
    paths = gen_fixtures.generate_all(first)
    expected = gen_fixtures.ALL_FIXTURES
    assert len(expected) == 15
    assert sorted(paths) == sorted(expected)
    for name in expected:
        assert (first / name).is_file(), name
    second = tmp_path_factory.mktemp("fixtures") / "run2"
    gen_fixtures.generate_all(second)
    assert _digests(first) == _digests(second)
    return first
