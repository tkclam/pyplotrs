"""What a release ships: workflows, metadata, the README on PyPI, repository files."""

import pathlib
import re
import tomllib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CI = ROOT / ".github/workflows/CI.yml"

needs_repository = pytest.mark.skipif(not CI.exists(), reason="not in the sdist")


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def project() -> dict:
    return tomllib.loads(read("pyproject.toml"))


def jobs() -> dict[str, str]:
    """Each CI job's text, by name (the tests have no YAML parser)."""
    parts = re.split(
        r"^  (\w+):\n", CI.read_text(encoding="utf-8").split("\njobs:\n")[1], flags=re.M
    )
    return dict(zip(parts[1::2], parts[2::2], strict=True))


@needs_repository
def test_ci_runs_on_every_branch():
    trigger = CI.read_text(encoding="utf-8").split("\npermissions:")[0]
    assert "branches: ['**'" in trigger
    assert "pull_request:" in trigger


@needs_repository
def test_publishing_needs_a_tag_and_every_other_job():
    release = jobs()["release"]
    assert "if: startsWith(github.ref, 'refs/tags/')" in release
    needs = re.search(r"needs: \[(.*)\]", release)
    assert needs and set(needs[1].split(", ")) == set(jobs()) - {"release"}
    publishing = [name for name, text in jobs().items() if "uv publish" in text]
    assert publishing == ["release"]


@needs_repository
def test_every_wheel_is_tested_on_the_oldest_and_newest_python():
    wheels = jobs()["wheels"]
    assert "matrix.test" not in wheels  # a flag a new platform could forget
    tests = [step for step in wheels.split("\n      - ") if step.startswith("name: Test the wheel")]
    assert len(tests) == 2  # Alpine for musl, the runner itself for the rest
    for step in tests:
        assert '"$OLDEST_PYTHON" "$NEWEST_PYTHON"' in step
        assert '-c "$SMOKE"' in step and "pytest -q" in step
    oldest = re.search(r'OLDEST_PYTHON: "(.*?)"', CI.read_text(encoding="utf-8"))
    assert oldest and project()["project"]["requires-python"] == f">={oldest[1]}"


def test_sdist_carries_the_tests():
    include = {i["path"] for i in project()["tool"]["maturin"]["include"]}
    assert {"tests/*.py", "examples/*.py", "tools/*", "docs/*.md"} <= include
