from pathlib import Path

from gen import render


def build(workdir: Path, seed: int) -> None:
    render(workdir, seed)
