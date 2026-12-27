"""Saving figures from forked processes and from several threads."""

from __future__ import annotations

import multiprocessing
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

import pyplotrs as pp

# A pool in a child of a process that has saved every kind of figure. It runs in
# its own interpreter, so that a hang fails the test instead of the test run.
FORKED = """
import multiprocessing as mp
import pyplotrs as pp

def job(fmt):
    fig, ax = pp.subplots()
    ax.scatter(range(20000), [i * i % 977 for i in range(20000)])
    ax.imshow([[i * j % 7 for i in range(300)] for j in range(300)], extent=(0, 9, 0, 9))
    return fig.to_bytes(fmt)

if __name__ == "__main__":
    kinds = ["png", "pdf", "svg"]
    want = [job(k) for k in kinds]
    with mp.get_context("fork").Pool(2) as pool:
        got = pool.map_async(job, kinds * 2).get(timeout=30)
    assert got == want * 2
"""


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods() or sys.platform == "darwin",
    reason="needs fork",
)
def test_a_forked_pool_saves_after_its_parent_has():
    run = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", FORKED],
        capture_output=True,
        encoding="utf-8",
        timeout=90,
    )
    assert run.returncode == 0, run.stderr[-2000:]


def test_threads_save_the_same_files():
    def job(fmt):
        fig, ax = pp.subplots()
        ax.scatter(range(20000), [i * i % 977 for i in range(20000)])
        return fig.to_bytes(fmt)

    kinds = ["png", "svg"]
    want = [job(k) for k in kinds]
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(job, kinds * 8)) == want * 8
