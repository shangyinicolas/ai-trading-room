from pathlib import Path

import pytest

from guard.__main__ import run


async def test_guard_needs_its_config(tmp_path: Path) -> None:
    (tmp_path / "config" / "local").mkdir(parents=True)
    with pytest.raises(SystemExit, match=r"guard.yaml"):
        await run(tmp_path)
