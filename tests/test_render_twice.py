"""Rendering only reads the figure, so any number of threads can do it at once."""

from __future__ import annotations

import pickle
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

import pyplotrs as pp


def everything():
    fig = pp.figure(nrows=2, ncols=3, figsize=(420, 260), sharex=True)
    plain, image = fig.add_axes(0, 0), fig.add_axes(1, 0)
    polar, box = fig.add_axes(0, 1, projection="polar"), fig.add_axes(1, 1, projection="3d")
    busy, cut = fig.add_axes(0, 2), fig.add_axes(1, 2)
    plain.line([0, 12345], [0, 1], label="line")
    plain.set(title="a title that is much too long for one line", ylabel="speed (mm/s)")
    fig.colorbar(image.imshow(np.arange(12.0).reshape(3, 4)), label="signal\n(a.u.)")
    theta = np.linspace(0, 6, 50)
    polar.line(theta, 1 + np.cos(theta), label="r")
    polar.fill(theta, np.ones(50))
    polar.legend()
    box.line([0, 1], [0, 1], [0, 1])
    busy.scatter([0, 12345], [0, 1], label="points")
    busy.twinx().line([0, 12345], [0, 1e6], label="twin")
    busy.inset_axes((0.5, 0.2, 0.4, 0.4)).line([0, 1], [0, 1])
    busy.legend()
    cut.bar(["one", "two"], [3, 900])
    cut.set(ybreak=(10, 800))
    fig.legend("bottom")
    return fig


def state(fig) -> bytes:
    # Where the last drawing put things is recorded, and nothing else.
    return pickle.dumps(fig)


def test_rendering_leaves_the_figure_as_it_was():
    fig = everything()
    before = state(fig)
    fig.to_bytes("svg")
    assert state(fig) == before


@pytest.fixture
def busy_interpreter():
    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    yield
    sys.setswitchinterval(interval)


def test_one_figure_renders_the_same_from_many_threads(busy_interpreter):
    fig = everything()
    alone = fig.to_bytes("svg")
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: fig.to_bytes("svg"), range(48)))
    assert all(r == alone for r in results)
