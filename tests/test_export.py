"""Tests for exporting expenses to an Excel workbook."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from openpyxl import Workbook, load_workbook

from expenses import storage
from expenses.cli import main
from expenses.storage import Expense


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


def make_expense(day="2024-05-01", amount="4.50", category="coffee", note=""):
    return Expense(
        date=date.fromisoformat(day),
        amount=Decimal(amount),
        category=category,
        note=note,
    )


def test_export_writes_header_and_rows_oldest_first(run, csv_file, tmp_path):
    run("add", "2.50", "--date", "2024-05-02", "--category", "food")
    run(
        "add",
        "4.00",
        "--date",
        "2024-05-01",
        "--category",
        "coffee",
        "--note",
        "latte",
    )
    destination = tmp_path / "report.xlsx"

    code, out, err = run("export", str(destination))

    assert (code, err) == (0, "")
    assert out.strip() == f"Exported 2 expense(s) to {destination}"
    workbook = load_workbook(destination)
    sheet = workbook.active
    assert sheet.title == "Expenses"
    assert [cell.value for cell in sheet[1]] == ["Date", "Amount", "Category", "Note"]
    assert [cell.value for cell in sheet[2]] == [
        datetime(2024, 5, 1),
        4.0,
        "coffee",
        "latte",
    ]
    assert [cell.value for cell in sheet[3]] == [
        datetime(2024, 5, 2),
        2.5,
        "food",
        None,
    ]
    assert sheet["A2"].number_format == "yyyy-mm-dd"
    assert sheet["B2"].number_format == "0.00"


def test_export_empty_history_writes_header_only(run, tmp_path):
    destination = tmp_path / "empty.xlsx"

    code, out, err = run("export", str(destination))

    assert (code, err) == (0, "")
    assert out.strip() == f"Exported 0 expense(s) to {destination}"
    sheet = load_workbook(destination).active
    assert sheet.max_row == 1
    assert [cell.value for cell in sheet[1]] == ["Date", "Amount", "Category", "Note"]


def test_export_month_filter_only_includes_that_month(run, csv_file, tmp_path):
    run("add", "1.00", "--date", "2024-05-31", "--category", "food")
    run("add", "2.00", "--date", "2024-06-01", "--category", "travel")
    destination = tmp_path / "may.xlsx"

    code, out, err = run("export", str(destination), "--month", "2024-05")

    assert (code, err) == (0, "")
    assert out.strip() == f"Exported 1 expense(s) for 2024-05 to {destination}"
    sheet = load_workbook(destination).active
    assert sheet.max_row == 2
    assert sheet["A2"].value == datetime(2024, 5, 31)
    assert sheet["C2"].value == "food"


def test_export_rejects_bad_month_without_writing_a_file(run, tmp_path):
    destination = tmp_path / "bad.xlsx"

    code, out, err = run("export", str(destination), "--month", "2024-13")

    assert (code, out) == (2, "")
    assert "invalid month" in err
    assert not destination.exists()


def test_export_keeps_notes_with_csv_special_characters(run, csv_file, tmp_path):
    note = 'lunch, "the big one"\nwith tea'
    run(
        "add",
        "7.50",
        "--date",
        "2024-05-01",
        "--category",
        "food",
        "--note",
        note,
    )
    destination = tmp_path / "notes.xlsx"

    code, _, err = run("export", str(destination))

    assert (code, err) == (0, "")
    assert load_workbook(destination).active["D2"].value == note


def test_export_creates_parent_directories(run, csv_file, tmp_path):
    run("add", "1.00", "--date", "2024-05-01")
    destination = tmp_path / "nested" / "reports" / "expenses.xlsx"

    code, _, err = run("export", str(destination))

    assert (code, err) == (0, "")
    assert load_workbook(destination).active["A2"].value == datetime(2024, 5, 1)


def test_export_leaves_the_csv_unchanged(run, csv_file, tmp_path):
    run("add", "1.00", "--date", "2024-05-01", "--category", "coffee")
    before = csv_file.read_text()

    code, _, err = run("export", str(tmp_path / "out.xlsx"))

    assert (code, err) == (0, "")
    assert csv_file.read_text() == before


def test_export_overwrites_an_existing_workbook(run, csv_file, tmp_path):
    run("add", "3.00", "--date", "2024-05-01")
    destination = tmp_path / "existing.xlsx"
    old = Workbook()
    old.active.title = "Old"
    old.save(destination)

    code, _, err = run("export", str(destination))

    assert (code, err) == (0, "")
    workbook = load_workbook(destination)
    assert workbook.sheetnames == ["Expenses"]
    assert workbook.active["B2"].value == 3.0


def test_export_reports_filesystem_errors(run, csv_file, tmp_path):
    run("add", "1.00", "--date", "2024-05-01")
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("in the way")

    code, out, err = run("export", str(blocker / "out.xlsx"))

    assert (code, out) == (1, "")
    assert "error:" in err


def test_export_expenses_function_returns_count_and_writes_workbook(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.save_expenses(
        path,
        [
            make_expense("2024-06-01", "2.00", category="travel"),
            make_expense("2024-05-01", "1.00", category="coffee", note="latte"),
        ],
    )
    destination = tmp_path / "direct.xlsx"

    assert storage.export_expenses(path, destination) == 2
    assert storage.export_expenses(path, destination, month="2024-05") == 1

    sheet = load_workbook(destination).active
    assert sheet.max_row == 2
    assert sheet["A2"].value == datetime(2024, 5, 1)
    assert sheet["B2"].value == 1.0


def test_export_leaves_no_temporary_files_behind(run, csv_file, tmp_path):
    run("add", "1.00", "--date", "2024-05-01")
    destination = tmp_path / "report.xlsx"

    code, _, err = run("export", str(destination))

    assert (code, err) == (0, "")
    assert sorted(entry.name for entry in tmp_path.iterdir()) == [
        "expenses.csv",
        "report.xlsx",
    ]
