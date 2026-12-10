"""Verify the package location before pytest can collect tests."""

import sys
from importlib.util import find_spec
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    expected = root / "src" / "tosai" / "__init__.py"
    spec = find_spec("tosai")
    if spec is None or spec.origin is None or Path(spec.origin).resolve() != expected:
        raise SystemExit("Isolated pytest requires tosai from this copy's src directory.")

    import pytest

    return pytest.main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
