#!/usr/bin/env python3
"""Regenerate ``THIRD-PARTY-NOTICES.md`` from the resolved Cargo graph.

Each wheel is a binary redistribution of the crates in ``Cargo.lock``, and their
licenses (MIT, BSD-3-Clause, Apache-2.0, Unicode-3.0) require the copyright
notice and license text to travel with the binary. So the file carries the texts,
read from the crates' own sources in the local Cargo registry.

Run from the repository root::

    python tools/gen_third_party_notices.py

and commit the result. ``--check`` writes nothing and exits with 1 if the
committed file is out of date (2 if cargo cannot resolve the graph); a test runs
it.

Assets that are not Cargo dependencies - the fonts and the colormap tables -
have their own notice files and are only pointed to here.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "THIRD-PARTY-NOTICES.md"

#: Licenses we accept in the dependency tree. Anything outside this set is a
#: deliberate decision someone has to make, so the script fails rather than
#: quietly writing it into the notice file.
ALLOWED = {
    "0BSD",
    "Apache-2.0",
    "Apache-2.0 WITH LLVM-exception",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "BSL-1.0",
    "CC0-1.0",
    "ISC",
    "MIT",
    "MIT-0",
    "MPL-2.0",
    "Unicode-3.0",
    "Unicode-DFS-2016",
    "Unlicense",
    "Zlib",
}

HEADER = """\
# Third-party notices

pyplotrs is distributed under the MIT license (see [`LICENSE`](LICENSE)). The
wheels additionally contain third-party material, listed here so that a
redistributor has a single file to carry.

This file is generated - run `python tools/gen_third_party_notices.py` after
changing a dependency, and commit the result. `tests/test_project.py` checks
that it is current.

## Bundled assets

| Asset | License | Notice |
|---|---|---|
| Liberation Sans (body text) | SIL OFL 1.1 | [`crates/engine/fonts/LiberationSans-OFL.txt`](crates/engine/fonts/LiberationSans-OFL.txt) |
| STIX Two Math (`$...$` math) | SIL OFL 1.1 | [`crates/engine/fonts/STIXTwoMath-OFL.txt`](crates/engine/fonts/STIXTwoMath-OFL.txt) |
| DejaVu Sans, math symbol subset (`$...$` math) | Bitstream Vera | [`crates/engine/fonts/DejaVuSans-LICENSE.txt`](crates/engine/fonts/DejaVuSans-LICENSE.txt) |
| Fira Math (sans `$...$` math) | SIL OFL 1.1 | [`crates/engine/fonts/FiraMath-OFL.txt`](crates/engine/fonts/FiraMath-OFL.txt) |
| Colormap and palette tables | CC0-1.0, CC-BY-4.0, MIT, BSD-3-Clause | [`THIRD_PARTY_COLORMAPS.md`](THIRD_PARTY_COLORMAPS.md) |
| krilla (PDF backend, vendored fork) | MIT OR Apache-2.0 | [`vendor/krilla-0.8.2/PYPLOTRS_PATCH.md`](vendor/krilla-0.8.2/PYPLOTRS_PATCH.md) |

## Rust dependencies

Statically linked into `pyplotrs._core`, the extension module in every
wheel, or run while building it. Dual- and multi-licensed crates are listed with
the upstream expression; pyplotrs takes each under the option whose text is
reproduced below. The Rust standard library, also linked, is under MIT OR
Apache-2.0, copyright The Rust Project Contributors.
"""

#: The options of a multi-licensed crate, best first. Its files for the others are left out.
OPTIONS = ("MIT", "ZLIB", "BOOST", "APACHE", "0BSD", "UNLICENSE")
LICENSE_FILE = re.compile(r"(LICEN[SC]E|COPYING|COPYRIGHT|NOTICE|UNLICENSE)", re.IGNORECASE)


def license_text(pkg: dict) -> str:
    """The license files in a crate's sources, for one of the options it offers."""
    folder = Path(pkg["manifest_path"]).parent
    files = sorted(f for f in folder.iterdir() if f.is_file() and LICENSE_FILE.match(f.name))
    if not files:
        raise SystemExit(f"error: {pkg['name']} {pkg['version']} ships no license file")
    offered = [o for o in OPTIONS if any(o in f.name.upper() for f in files)]
    files = [f for f in files if not any(o in f.name.upper() for o in offered[1:])]
    texts = [f.read_text(encoding="utf-8").strip("\n") for f in files]
    return "\n\n".join("\n".join(line.rstrip() for line in t.splitlines()) for t in texts)


def main() -> int:
    cargo = subprocess.run(
        ["cargo", "metadata", "--format-version", "1", "--all-features"],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
    )
    if cargo.returncode:
        print(cargo.stderr, file=sys.stderr)
        return 2
    meta = json.loads(cargo.stdout)

    workspace = set(meta["workspace_members"])
    by_license: dict[str, list[tuple[str, str]]] = defaultdict(list)
    by_text: dict[str, list[str]] = defaultdict(list)
    unknown: list[tuple[str, str]] = []

    for pkg in meta["packages"]:
        if pkg["id"] in workspace:
            continue  # pyplotrs' own crates
        expr = pkg.get("license") or "NOT DECLARED"
        by_license[expr].append((pkg["name"], pkg["version"]))
        by_text[license_text(pkg)].append(f"{pkg['name']} {pkg['version']}")
        terms = {
            t.strip()
            for part in expr.replace("/", " OR ").split(" OR ")
            for t in part.split(" AND ")
        }
        terms = {t.strip("()") for t in terms}
        if not terms & ALLOWED:
            unknown.append((pkg["name"], expr))

    if unknown:
        for name, expr in unknown:
            print(f"error: {name} has license {expr!r}, which is not in ALLOWED", file=sys.stderr)
        return 1

    total = sum(len(v) for v in by_license.values())
    lines = [HEADER, f"\n{total} crates, grouped by license expression.\n"]
    for expr in sorted(by_license):
        crates = sorted(by_license[expr])
        lines.append(f"\n### {expr}\n")
        lines.append(", ".join(f"`{n} {v}`" for n, v in crates) + "\n")

    lines.append("\n## License texts\n")
    for text, crates in sorted(by_text.items(), key=lambda item: min(item[1])):
        lines.append(f"\n### {', '.join(sorted(crates))}\n\n```text\n{text}\n```\n")
    text = "".join(lines)
    if "--check" in sys.argv[1:]:
        if OUT.read_text(encoding="utf-8") == text:
            return 0
        print(f"error: {OUT.name} is out of date; run {sys.argv[0]}", file=sys.stderr)
        return 1
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {total} crates, {len(by_license)} license expressions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
