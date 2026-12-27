"""The documentation: every example runs, and the reference covers every public name."""

import inspect
import io
import pathlib
import pkgutil
import re
import runpy
import textwrap
import webbrowser

import pytest

import pyplotrs as pp

np = pytest.importorskip("numpy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]


def namespace() -> dict:
    """The names the examples use without defining them, as they are used there."""
    rng = np.random.default_rng(1)
    x = np.linspace(0.5, 9.5, 40)
    X, Y = np.meshgrid(x, x)
    fig, axs = pp.subplots(2, 2)
    ax = axs[0][0]
    axp, ax3 = pp.subplots(projection="polar")[1], pp.subplots(projection="3d")[1]
    z = np.exp(-((X - 5) ** 2 + (Y - 5) ** 2) / 9)
    a, b, c = (rng.normal(m, 1, 30) for m in (1, 2, 3))
    return {
        "pp": pp, "np": np, "fig": fig, "ax": ax, "ax3": ax3, "axp": axp, "axs": axs,
        "x": x, "y": 2 + np.sin(x), "t": x, "v": np.cos(x), "e": [0.1, 0.2, 0.3],
        "z": z, "X": X, "Y": Y, "Z": z, "im": ax.imshow(z), "a": a, "b": b,
        "control": a, "drug_a": b, "drug_b": c, "names": ["a", "b", "c"], "h": [1, 2, 3],
        "theta": x, "r": x, "headings": x, "buffer": io.BytesIO(), "anomaly": z - 0.5, "f": lambda i: fig,
        "labels": rng.integers(0, 3, (6, 8)), "n": 3,
    }  # fmt: skip


def examples() -> list:
    """Every Python block of every page as ``(page, line, code)``, but for matplotlib's own."""
    found = []
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        for m in re.finditer(r"^( *)```python(.*?)\n(.*?)^\1```", text, flags=re.M | re.S):
            line = text.count("\n", 0, m.start()) + 1
            if "matplotlib" not in m[2]:
                found.append(pytest.param(page, line, m[3], id=f"{page.stem}:{line}"))
    return found


@pytest.mark.parametrize(("page", "line", "code"), examples())
def test_every_example_runs(page, line, code, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(webbrowser, "open", lambda url: None)
    names = namespace()
    # Pad with newlines, so that a traceback has the line of the page.
    exec(compile("\n" * line + textwrap.dedent(code), str(page), "exec"), names)
    names["fig"].to_bytes("svg")


def documented() -> dict[str, object]:
    """What the ``:::`` directives of the reference show, by its path."""
    shown = {}
    api = (ROOT / "docs/api.md").read_text(encoding="utf-8")
    for path in re.findall(r"^::: (pyplotrs\.\S+)$", api, re.M):
        target = shown[path] = pkgutil.resolve_name(path)
        if inspect.ismodule(target):
            own = [n for n, m in vars(target).items() if inspect.getmodule(m) is target]
            names = getattr(target, "__all__", [n for n in own if n[0] != "_"])
            shown |= {f"{path}.{n}": getattr(target, n) for n in names}
    return shown


def functions() -> dict[str, object]:
    """Every function and method that the reference shows, by its path."""
    found = {}
    for path, member in documented().items():
        if inspect.isfunction(member):
            found[path] = member
        elif inspect.isclass(member):
            methods = inspect.getmembers(member, inspect.isfunction)
            found |= {f"{path}.{n}": m for n, m in methods if not n.startswith("_")}
    return found


def docstring_examples() -> list:
    """The code after each ``::`` in the docstrings of the reference and its modules."""
    objects = {**documented(), **functions(), "pyplotrs": pp, "pyplotrs.themes": pp.themes}
    found = []
    for path, member in objects.items():
        if not getattr(member, "__module__", getattr(member, "__name__", "")).startswith(
            "pyplotrs"
        ):
            continue
        blocks = re.findall(r"::\n\n((?:    .*\n|\n)+)", (inspect.getdoc(member) or "") + "\n")
        found += [pytest.param(textwrap.dedent(b), id=f"{path}-{i}") for i, b in enumerate(blocks)]
    return found


@pytest.mark.parametrize("code", docstring_examples())
def test_every_docstring_example_runs(code, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    names = namespace()
    exec(code, names)
    names["fig"].to_bytes("svg")


def translations(page: str) -> list[str]:
    """The code in the last column of a page's ``old | new`` tables."""
    text = (ROOT / "docs" / page).read_text(encoding="utf-8")
    rows = re.findall(r"^\| .* \| (.*) \|$", text, flags=re.M)
    return [code for row in rows for code in re.findall(r"`([^`]+)`", row)]


@pytest.mark.parametrize(
    "code", translations("migrating-from-matplotlib.md") + translations("changelog.md")
)
def test_every_translation_runs(code, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    exec(code, namespace())


def headings(page: str) -> set[str]:
    text = (ROOT / "docs" / page).read_text(encoding="utf-8")
    text = re.sub(r"^```.*?^```", "", text, flags=re.M | re.S)
    titles = re.findall(r"^#+ (.*)$", text, flags=re.M)
    return {re.sub(r"[^\w]+", "-", t.replace("`", "").lower()).strip("-") for t in titles}


def test_old_addresses_lead_to_existing_pages(tmp_path):
    """The README of 0.1.0, on PyPI for good, links to the documentation of its time."""
    hook = runpy.run_path(str(ROOT / "tools/mkdocs_hooks.py"))
    for old, new in hook["REDIRECTS"].items():
        if not new.startswith("https://"):
            page, _, heading = new.partition("#")
            assert not heading or heading in headings(page), f"{old} -> {new}"
        assert not (ROOT / f"docs/{old}.md").exists(), old
    (tmp_path / "guide").mkdir()
    hook["on_post_build"]({"site_dir": str(tmp_path)})
    linked = "installation quickstart tutorial guide/figure-and-axes guide/performance api/figure"
    for old in [*linked.split(), "about/license"]:
        assert "http-equiv" in (tmp_path / old / "index.html").read_text(encoding="utf-8")
    assert "url=../../guide/#saving" in (tmp_path / "guide/saving/index.html").read_text(
        encoding="utf-8"
    )
    assert (ROOT / "docs/migrating-from-matplotlib.md").exists()  # same address as before


def test_images_in_the_docs_exist():
    for page in PAGES[1:]:
        for image in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", page.read_text(encoding="utf-8")):
            assert (page.parent / image).exists(), f"{page.name}: {image}"


def test_the_reference_covers_every_public_name():
    shown = {id(member) for member in documented().values()}
    public = {n: getattr(pp, n) for n in pp.__all__ if n != "__version__"}
    public |= {f"themes.{n}": getattr(pp.themes, n) for n in ("Theme", "get_theme", "set_theme")}
    del public["themes"]
    assert [n for n, member in public.items() if id(member) not in shown] == []
    # Inherited members such as Axes.legend are shown only on request.
    assert "inherited_members: true" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")


def test_everything_in_the_reference_has_a_docstring():
    """MkDocs leaves out what has none."""
    # Artists, and the methods of norms and the like, are mostly for the library itself.
    internal = re.compile(r"pyplotrs\.(artists\.|(norms|scales|ticker)\.\w+\.)")
    silent = [
        path
        for path, member in {**documented(), **functions()}.items()
        if callable(member) and not inspect.getdoc(member) and not internal.match(path)
    ]
    assert silent == []


def test_every_parameter_of_a_plot_is_explained():
    data = set("xyzXYZ")  # named by what they are
    unexplained = [
        f"{path}({name})"
        for path, function in functions().items()
        if "Axes" in path or "igure" in path or "subplot" in path or "nimat" in path
        for name, p in inspect.signature(function).parameters.items()
        if name not in {"self", *data} and p.kind not in (p.VAR_KEYWORD, p.VAR_POSITIONAL)
        if not re.search(rf"\b{name}\b", inspect.getdoc(function) or "")
    ]
    assert unexplained == []
