"""Text as the backends write it: fonts, ids, odd characters, deep math."""

from __future__ import annotations

import pytest

import pyplotrs as pp


@pytest.mark.parametrize("fmt", ["png", "pdf", "svg"])
def test_math_nested_too_deeply_is_an_error(fmt):
    fig, ax = pp.subplots()
    ax.set(title="$" + "{" * 100_000 + "x" + "}" * 100_000 + "$")
    with pytest.raises(ValueError, match="nest"):
        fig.to_bytes(fmt)
    ax.set(title="$" + "x^{" * 20 + "x" + "}" * 20 + "$")
    assert fig.to_bytes(fmt)
