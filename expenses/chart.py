"""Render monthly expense totals as a PNG bar chart."""

from __future__ import annotations

import os
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from . import storage
from .storage import ExpenseError

# Chart size and resolution are fixed so the PNG is predictable everywhere
# matplotlib runs, regardless of the user's rc file.
FIGURE_SIZE = (8, 4.5)
FIGURE_DPI = 100
BAR_COLOR = "#4472c4"


def build_monthly_chart(totals: Sequence[tuple[str, Decimal]]) -> Figure:
    """Build a bar chart from ``(month, total)`` pairs.

    The Agg canvas is attached explicitly: the command only ever writes a file,
    so it must not need a display or try to open a GUI window.
    """
    if not totals:
        raise ExpenseError("no expenses to chart")

    months = [month for month, _ in totals]
    amounts = [float(total) for _, total in totals]

    figure = Figure(figsize=FIGURE_SIZE, dpi=FIGURE_DPI)
    FigureCanvasAgg(figure)
    axes = figure.add_subplot()

    bars = axes.bar(months, amounts, color=BAR_COLOR, width=0.6)
    axes.bar_label(bars, labels=[f"{amount:.2f}" for amount in amounts], padding=3)
    axes.set_title("Monthly totals")
    axes.set_xlabel("Month")
    axes.set_ylabel("Amount")
    axes.margins(y=0.15)
    axes.grid(axis="y", color="#d9d9d9", linewidth=0.8)
    axes.set_axisbelow(True)
    if len(months) > 8:
        axes.tick_params(axis="x", labelrotation=45)

    figure.tight_layout()
    return figure


def _save_figure(figure: Figure, destination: Path) -> None:
    """Write ``figure`` to ``destination`` through a temporary PNG file."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle_fd, temp_name = tempfile.mkstemp(
        dir=str(destination.parent), prefix=f"{destination.name}.", suffix=".png"
    )
    os.close(handle_fd)
    try:
        figure.savefig(temp_name, format="png", dpi=FIGURE_DPI)
        if destination.exists():
            # Keep the original permissions instead of mkstemp's 0600.
            os.chmod(temp_name, destination.stat().st_mode & 0o777)
        os.replace(temp_name, destination)
    except BaseException:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


def save_monthly_chart(path: Path, destination: Path) -> int:
    """Save a bar chart of monthly totals from ``path`` to ``destination``.

    Returns the number of months plotted. An expense history with no rows is
    an error, so the command doesn't leave behind an empty chart.
    """
    totals = storage.monthly_totals(storage.load_expenses(path))
    figure = build_monthly_chart(totals)
    _save_figure(figure, destination)
    return len(totals)
