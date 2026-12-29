"""What a release ships: workflows, metadata, the README on PyPI, repository files."""

import pathlib
import re
import tomllib

import pytest

import pyplotrs as pp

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
    assert {"tests/*.py", "examples/*.py", "tools/*", "docs/**/*"} <= include


@needs_repository
def test_dependabot_leaves_the_krilla_pair_alone():
    ignored = read(".github/dependabot.yml").split("ignore:")[1].split("package-ecosystem")[0]
    assert set(re.findall(r"dependency-name: (\S+)", ignored)) == {"krilla", "skrifa"}
    lock = tomllib.loads(read("Cargo.lock"))["package"]
    assert [p["name"] for p in lock].count("skrifa") == 1  # one font stack in the wheel


@needs_repository
def test_advisories_are_checked_on_a_schedule():
    audit = read(".github/workflows/advisories.yml")
    assert "schedule:" in audit and "cargo audit" in audit


def test_readme_works_on_pypi():
    """PyPI renders the README away from the repository, so relative targets are dead there."""
    targets = re.findall(r'\]\(([^)]+)\)|(?:src|href)="([^"]+)"', read("README.md"))
    targets = [a or b for a, b in targets]
    assert [t for t in targets if not t.startswith("https://")] == []
    here = (
        r"https://(?:raw\.githubusercontent|github)\.com/tkclam/pyplotrs/(?:blob/|tree/)?main/(.+)"
    )
    files = [m[1] for t in targets if (m := re.fullmatch(here, t))]
    assert len(files) >= 3
    if CI.exists():
        assert [f for f in files if not (ROOT / f).exists()] == []
    site = r"https://tkclam\.github\.io/pyplotrs/(?:([\w/-]+)/)?"
    pages = [m[1] or "index" for t in targets if (m := re.fullmatch(site, t))]
    assert pages and [p for p in pages if not (ROOT / f"docs/{p}.md").exists()] == []


DOCUMENTS = [
    "README.md",
    "CONTRIBUTING.md",
    "RELEASING.md",
    "SECURITY.md",
    "THIRD-PARTY-NOTICES.md",
    "THIRD_PARTY_COLORMAPS.md",
    "crates/engine/fonts/NOTICE.md",
    "vendor/krilla-0.8.2/PYPLOTRS_PATCH.md",
    ".gitattributes",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/ISSUE_TEMPLATE/bug_report.yml",
    ".github/workflows/CI.yml",
    ".github/workflows/docs.yml",
]


@needs_repository
@pytest.mark.parametrize("name", DOCUMENTS)
def test_repository_files_name_things_that_exist(name):
    text = re.sub(r"https?://\S+", "", read(name))
    top = r"\.github|benchmarks|crates|docs|examples|python|tests|tools|vendor"
    paths = re.findall(rf"(?<![\w./-])(?:{top})/[\w./*-]*\w", text)
    assert [p for p in paths if not any(ROOT.glob(p))] == []
    calls = re.findall(r"\b(?:pyplotrs|pp)\.(\w+)\(", text)
    assert [c for c in calls if not hasattr(pp, c)] == []


@needs_repository
def test_citation_has_the_current_version():
    assert f"\nversion: {pp.__version__}\n" in read("CITATION.cff")


def test_every_linked_crate_has_its_license_text():
    notices = read("THIRD-PARTY-NOTICES.md").split("\n## License texts\n")[1]
    sections = re.findall(r"^### ([^\n]*)\n\n```text\n(.*?)\n```$", notices, flags=re.M | re.S)
    covered = {crate for names, text in sections if len(text) > 200 for crate in names.split(", ")}
    lock = tomllib.loads(read("Cargo.lock"))["package"]
    crates = {f"{p['name']} {p['version']}" for p in lock if not p["name"].startswith("pyplotrs")}
    assert crates - covered == set()
    files = project()["project"]["license-files"]
    assert "THIRD-PARTY-NOTICES.md" in files
    assert [f for f in files if not list(ROOT.glob(f))] == []


def test_every_colormap_source_has_its_license_text():
    text = read("THIRD_PARTY_COLORMAPS.md").split("\n## License texts\n")[1]
    sections = dict(re.findall(r"^### ([^\n]*)\n\n```text\n(.*?)\n```$", text, flags=re.M | re.S))
    assert set(sections) == {"matplotlib", "ColorBrewer", "Yorick/GIST", "cmocean", "seaborn"}
    assert all(re.search(r"Copyright|copyright", t) and len(t) > 500 for t in sections.values())


@needs_repository
def test_workflows_run_actions_by_their_commit():
    uses = [
        u
        for f in ROOT.glob(".github/workflows/*.yml")
        for u in re.findall(r"uses: (.*)", f.read_text(encoding="utf-8"))
    ]
    assert len(uses) > 10
    assert [u for u in uses if not re.fullmatch(r"[\w./-]+@[0-9a-f]{40}  # v\d+", u)] == []


def test_the_changelog_covers_this_version():
    first = re.search(r"^## (.*)$", read("docs/changelog.md"), flags=re.M)
    assert first and first[1].split()[0] == pp.__version__  # nothing above it, such as Unreleased
