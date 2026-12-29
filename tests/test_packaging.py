"""What ships: licenses, metadata, source layout and documentation files."""

import ast
import pathlib
import re
import sys
import tomllib

import pytest

import pyplotrs as pp

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
CARGO = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))
LICENSES = {p for g in PROJECT["project"]["license-files"] for p in ROOT.glob(g)}
SOURCES = sorted((ROOT / "python/pyplotrs").glob("*.py"))
EXAMPLES = sorted((ROOT / "examples").glob("*.py"))

pytestmark = pytest.mark.skipif(not (ROOT / "vendor").is_dir(), reason="needs the repository")


def test_every_named_file_exists():
    for pattern in PROJECT["project"]["license-files"]:
        assert list(ROOT.glob(pattern)), pattern
    for entry in PROJECT["tool"]["maturin"]["include"]:
        assert list(ROOT.glob(entry["path"])), entry


def test_bundled_fonts_ship_with_their_license():
    folder = ROOT / "crates/engine/fonts"
    fonts = [p for p in folder.iterdir() if p.suffix in (".ttf", ".otf")]
    notice = (folder / "NOTICE.md").read_text(encoding="utf-8")
    assert len(fonts) >= 5
    for font in fonts:
        assert font.name in notice, font.name
        text = font.name.split("-")[0]
        assert any(p.name.startswith(text) and p.suffix == ".txt" for p in LICENSES), font.name


def test_patched_crates_are_in_the_source_distribution():
    """Without them the sdist resolves to the unpatched crate, or not at all."""
    included = [e["path"] for e in PROJECT["tool"]["maturin"]["include"]]
    for name, spec in CARGO["patch"]["crates-io"].items():
        assert any(p.startswith(spec["path"]) for p in included), name
        assert any(ROOT / spec["path"] in p.parents for p in LICENSES), name


def test_the_package_is_typed_and_versioned_once():
    assert (pathlib.Path(pp.__file__).parent / "py.typed").is_file()
    assert PROJECT["project"]["dynamic"] == ["version"] and "version" not in PROJECT["project"]
    assert CARGO["workspace"]["package"]["publish"] is False
    for crate in CARGO["workspace"]["members"]:
        package = tomllib.loads((ROOT / crate / "Cargo.toml").read_text(encoding="utf-8"))[
            "package"
        ]
        for field in ("version", "rust-version", "publish", "license"):
            assert package[field] == {"workspace": True}, (crate, field)


def test_sources_parse_on_the_oldest_supported_python():
    floor = re.fullmatch(r">=3\.(\d+)", PROJECT["project"]["requires-python"])
    assert floor
    for path in [*SOURCES, *EXAMPLES]:
        ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, int(floor[1])))


def imports(path):
    """``(level, module)`` of every import that runs, leaving out type-only ones."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    typed = {
        id(n)
        for block in ast.walk(tree)
        if isinstance(block, ast.If) and ast.unparse(block.test) == "TYPE_CHECKING"
        for n in ast.walk(block)
    }
    for node in ast.walk(tree):
        if id(node) in typed:
            continue
        if isinstance(node, ast.Import):
            yield from ((0, a.name.split(".")[0]) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names = [node.module] if node.module else [a.name for a in node.names]
            yield from ((node.level, n.split(".")[0]) for n in names)


def test_only_the_standard_library_is_required():
    assert PROJECT["project"]["dependencies"] == []
    for path in SOURCES:
        for level, name in imports(path):
            # NumPy is imported only to convert a value that is already a NumPy one.
            allowed = level or name in sys.stdlib_module_names
            assert allowed or (
                path.name in ("_data.py", "axes.py", "scales.py") and name == "numpy"
            ), (
                path.name,
                name,
            )


def test_drawing_modules_do_not_depend_on_the_figure():
    for name in ("_axis", "_canvas", "_data", "_frame", "_legend", "artists", "text", "theme"):
        used = {m for level, m in imports(ROOT / f"python/pyplotrs/{name}.py") if level}
        assert not used & {"axes", "axes3d", "figure", "polar"}, name


def test_the_gallery_shows_every_example():
    gallery = (ROOT / "docs/gallery.md").read_text(encoding="utf-8")
    images = re.findall(r"\((gallery/[^)]+)\)", gallery)
    assert images and all((ROOT / "docs" / image).is_file() for image in images)
    for path in EXAMPLES:
        stem = path.stem.removesuffix("s")
        assert any(pathlib.Path(image).stem.startswith(stem) for image in images), path.name


@pytest.mark.parametrize("name", [".gitattributes", "vendor/krilla-0.8.2/PYPLOTRS_PATCH.md"])
def test_paths_in_repository_files_exist(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    paths = re.findall(r"(?:crates|assets|docs|tests|tools|python)/[\w.*/-]*\w", text)
    assert paths
    assert not [p for p in paths if not list(ROOT.glob(p))]
