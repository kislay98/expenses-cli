"""Tests for charting monthly expense totals as a PNG."""

from datetime import date
from decimal import Decimal

import pytest
from matplotlib.figure import Figure
from matplotlib.image import imread

from expenses import chart, storage
from expenses.cli import main
from expenses.storage import Expense

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def csv_file(tmp_path):
    return tmp_path / "expenses.csv"


@pytest.fixture
def run(csv_file, capsys):
    """Call main() with --file wired in; return (exit code, stdout, stderr)."""

    def _run(*args):
        code = main(["--file", str(csv_file), *args])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return _run


def make_expense(day, amount, category="other", note=""):
    return Expense(
        date=date.fromisoformat(day),
        amount=Decimal(amount),
        category=category,
        note=note,
    )


def test_monthly_totals_sums_each_month_oldest_first():
    expenses = [
        make_expense("2024-05-02", "2.00"),
        make_expense("2024-04-30", "1.25"),
        make_expense("2024-05-01", "3.50"),
        make_expense("2024-05-20", "0.25"),
    ]

    assert storage.monthly_totals(expenses) == [
        ("2024-04", Decimal("1.25")),
        ("2024-05", Decimal("5.75")),
    ]
    assert storage.monthly_totals([]) == []


def test_build_monthly_chart_draws_one_bar_per_month():
    totals = [("2024-04", Decimal("1.00")), ("2024-05", Decimal("16.50"))]

    figure = chart.build_monthly_chart(totals)

    assert isinstance(figure, Figure)
    assert len(figure.axes) == 1
    axes = figure.axes[0]
    assert axes.get_title() == "Monthly totals"
    assert axes.get_xlabel() == "Month"
    assert axes.get_ylabel() == "Amount"
    assert [label.get_text() for label in axes.get_xticklabels()] == [
        "2024-04",
        "2024-05",
    ]
    assert [patch.get_height() for patch in axes.patches] == [1.0, 16.5]
    assert [label.get_text() for label in axes.texts] == ["1.00", "16.50"]


def test_build_monthly_chart_rejects_no_data():
    with pytest.raises(storage.ExpenseError, match="no expenses to chart"):
        chart.build_monthly_chart([])


def test_chart_saves_a_png_with_monthly_bars(run, tmp_path):
    run("add", "2.50", "--date", "2024-05-02", "--category", "food")
    run("add", "4.00", "--date", "2024-05-01", "--category", "coffee")
    run("add", "1.00", "--date", "2024-04-30", "--category", "travel")
    destination = tmp_path / "chart.png"

    code, out, err = run("chart", str(destination))

    assert (code, err) == (0, "")
    assert out.strip() == f"Saved chart of 2 month(s) to {destination}"
    assert destination.read_bytes().startswith(PNG_SIGNATURE)
    # Fixed figure size and DPI make the PNG's dimensions predictable.
    assert imread(destination).shape[:2] == (450, 800)


def test_chart_empty_history_is_an_error_and_writes_nothing(run, tmp_path):
    destination = tmp_path / "chart.png"

    code, out, err = run("chart", str(destination))

    assert (code, out) == (2, "")
    assert "no expenses to chart" in err
    assert not destination.exists()


def test_chart_defaults_to_chart_png_in_the_current_directory(
    run, tmp_path, monkeypatch
):
    run("add", "1.00", "--date", "2024-05-01")
    monkeypatch.chdir(tmp_path)

    code, out, err = run("chart")

    assert (code, err) == (0, "")
    assert out.strip() == "Saved chart of 1 month(s) to chart.png"
    assert (tmp_path / "chart.png").read_bytes().startswith(PNG_SIGNATURE)


def test_chart_creates_parent_directories(run, tmp_path):
    run("add", "1.00", "--date", "2024-05-01")
    destination = tmp_path / "nested" / "reports" / "chart.png"

    code, _, err = run("chart", str(destination))

    assert (code, err) == (0, "")
    assert destination.read_bytes().startswith(PNG_SIGNATURE)


def test_chart_overwrites_an_existing_png(run, tmp_path):
    run("add", "3.00", "--date", "2024-05-01")
    destination = tmp_path / "existing.png"
    destination.write_bytes(b"not a png")

    code, _, err = run("chart", str(destination))

    assert (code, err) == (0, "")
    assert destination.read_bytes().startswith(PNG_SIGNATURE)


def test_chart_leaves_the_csv_unchanged_and_no_temporary_files(run, csv_file, tmp_path):
    run("add", "1.00", "--date", "2024-05-01", "--category", "coffee")
    before = csv_file.read_text()
    destination = tmp_path / "chart.png"

    code, _, err = run("chart", str(destination))

    assert (code, err) == (0, "")
    assert csv_file.read_text() == before
    assert sorted(entry.name for entry in tmp_path.iterdir()) == [
        "chart.png",
        "expenses.csv",
    ]


def test_chart_reports_filesystem_errors(run, csv_file, tmp_path):
    run("add", "1.00", "--date", "2024-05-01")
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("in the way")

    code, out, err = run("chart", str(blocker / "chart.png"))

    assert (code, out) == (1, "")
    assert "error:" in err


def test_save_monthly_chart_function_returns_month_count(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.save_expenses(
        path,
        [
            make_expense("2024-06-01", "2.00"),
            make_expense("2024-05-31", "1.00"),
            make_expense("2024-05-01", "3.00"),
        ],
    )
    destination = tmp_path / "direct.png"

    assert chart.save_monthly_chart(path, destination) == 2
    assert destination.read_bytes().startswith(PNG_SIGNATURE)
