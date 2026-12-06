"""End-to-end tests driving the CLI's argument parsing and output."""

import os
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from expenses import storage
from expenses.cli import main
from expenses.storage import ENV_FILE

RED = "\x1b[31m"
RESET = "\x1b[0m"


@pytest.fixture
def csv_file(tmp_path):
    return tmp_path / "expenses.csv"


@pytest.fixture
def run(csv_file, capsys, monkeypatch):
    """Call main() with --file wired in; return (exit code, stdout, stderr)."""
    # Output is never a terminal here, so make sure nothing in the environment
    # can force colours on and surprise the assertions below.
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.delenv("TTY_COMPATIBLE", raising=False)

    def _run(*args):
        code = main(["--file", str(csv_file), *args])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return _run


@pytest.fixture
def colour_run(run, monkeypatch):
    """Like `run`, but pretend stdout is a terminal so colour is emitted."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "1")
    return run


def test_add_writes_row_and_reports_it(run, csv_file):
    code, out, err = run("add", "4.50", "--date", "2024-05-01", "--category", "coffee", "--note", "latte")

    assert (code, err) == (0, "")
    assert "Added 4.50 on 2024-05-01 (coffee)" in out
    assert csv_file.read_text().splitlines()[1] == "2024-05-01,4.50,coffee,latte"


def test_add_defaults_to_today_and_other_category(run, csv_file):
    from datetime import date

    code, out, _ = run("add", "3")

    assert code == 0
    assert date.today().isoformat() in out
    assert csv_file.read_text().splitlines()[1].endswith(",3.00,other,")


def test_add_roundtrips_note_with_commas_quotes_and_newlines(run, csv_file):
    note = 'lunch, "the big one"\nwith tea'

    code, _, err = run(
        "add", "7.50", "--date", "2024-05-01", "--category", "food", "--note", note
    )

    assert (code, err) == (0, "")
    assert storage.load_expenses(csv_file)[0].note == note


def test_add_preserves_note_whitespace_and_trailing_newline(run, csv_file):
    note = "  line one\nline two\n"

    code, _, err = run(
        "add", "7.50", "--date", "2024-05-01", "--category", "food", "--note", note
    )

    assert (code, err) == (0, "")
    assert storage.load_expenses(csv_file)[0].note == note


def test_add_rejects_bad_amount(run):
    code, out, err = run("add", "banana")

    assert code == 2
    assert out == ""
    assert "invalid amount" in err


def test_add_rejects_bad_date(run):
    code, _, err = run("add", "1.00", "--date", "2024-99-99")
    assert code == 2
    assert "invalid date" in err


def test_list_is_empty_message_when_no_expenses(run):
    code, out, _ = run("list")
    assert code == 0
    assert "No expenses found." in out


def test_list_shows_rows_oldest_first_with_total(run):
    run("add", "2.50", "--date", "2024-05-02", "--category", "food")
    run("add", "4.00", "--date", "2024-05-01", "--category", "coffee", "--note", "latte")

    code, out, _ = run("list")
    lines = out.strip().splitlines()

    assert code == 0
    assert lines[0].split() == ["#", "DATE", "AMOUNT", "CATEGORY", "NOTE"]
    assert lines[1].split()[:3] == ["1", "2024-05-01", "4.00"]
    assert "latte" in lines[1]
    assert lines[2].split()[:3] == ["2", "2024-05-02", "2.50"]
    assert lines[3] == "2 expense(s), total 6.50"


def test_list_month_filter(run):
    run("add", "1.00", "--date", "2024-05-01")
    run("add", "2.00", "--date", "2024-06-01")

    code, out, _ = run("list", "--month", "2024-06")

    assert code == 0
    assert "2024-06-01" in out
    assert "2024-05-01" not in out
    assert "1 expense(s), total 2.00" in out


def test_list_keeps_numbers_stable_when_filtered_by_month(run):
    run("add", "1.00", "--date", "2024-05-01")
    run("add", "2.00", "--date", "2024-06-01")
    run("add", "3.00", "--date", "2024-06-02")

    _, out, _ = run("list", "--month", "2024-06")

    # Numbers come from the full history, so #2/#3 are still what `delete` wants.
    assert [line.split()[:2] for line in out.strip().splitlines()[1:3]] == [
        ["2", "2024-06-01"],
        ["3", "2024-06-02"],
    ]

    code, out, _ = run("delete", "2")
    _, after, _ = run("list")

    assert code == 0
    assert "2024-06-01" not in after
    assert "2024-06-02" in after


def test_delete_from_a_month_filtered_list_removes_the_selected_row(run):
    run("add", "1.00", "--date", "2024-05-01")
    run("add", "2.00", "--date", "2024-06-01", "--category", "food")
    run("add", "3.00", "--date", "2024-06-02", "--category", "food")
    run("add", "4.00", "--date", "2024-07-01")

    _, filtered, _ = run("list", "--month", "2024-06")
    june_rows = filtered.strip().splitlines()[1:-1]
    target = next(line for line in june_rows if "2024-06-02" in line)
    number = target.split()[0]

    # The filtered view shows #3, so deleting "3" must remove that June row,
    # not the third row of the filtered listing.
    assert number == "3"
    code, out, err = run("delete", number)

    assert (code, err) == (0, "")
    assert "Deleted #3: 3.00 on 2024-06-02 (food)" in out

    _, june_after, _ = run("list", "--month", "2024-06")
    assert [line.split()[:3] for line in june_after.strip().splitlines()[1:-1]] == [
        ["2", "2024-06-01", "2.00"]
    ]
    assert "1 expense(s), total 2.00" in june_after

    _, full_after, _ = run("list")
    assert [line.split()[:3] for line in full_after.strip().splitlines()[1:-1]] == [
        ["1", "2024-05-01", "1.00"],
        ["2", "2024-06-01", "2.00"],
        ["3", "2024-07-01", "4.00"],
    ]


def test_list_rejects_bad_month(run):
    code, _, err = run("list", "--month", "2024-13")
    assert code == 2
    assert "invalid month" in err


def test_list_shows_amounts_over_100_in_red(colour_run):
    colour_run("add", "150", "--date", "2024-05-01", "--category", "travel")
    colour_run("add", "100", "--date", "2024-05-02", "--category", "food")
    colour_run("add", "100.01", "--date", "2024-05-03", "--category", "food")

    code, out, err = colour_run("list")

    assert (code, err) == (0, "")
    assert f"{RED}150.00" in out
    assert f"{RED}100.01" in out  # a cent over the limit counts
    assert f"{RED}100.00" not in out  # exactly 100 is not over 100


def test_list_colours_total_over_100(colour_run):
    colour_run("add", "60", "--date", "2024-05-01")
    colour_run("add", "60", "--date", "2024-05-02")

    _, out, _ = colour_run("list")

    assert f"total {RED}120.00{RESET}" in out


def test_list_does_not_colour_a_total_under_100(colour_run):
    colour_run("add", "60", "--date", "2024-05-01")

    _, out, _ = colour_run("list")

    assert RED not in out
    assert "1 expense(s), total 60.00" in out


def test_list_is_plain_when_not_a_terminal(run):
    run("add", "150", "--date", "2024-05-01", "--category", "travel", "--note", "flight")

    _, out, _ = run("list")

    assert "\x1b[" not in out
    assert out == (
        "#  DATE        AMOUNT  CATEGORY  NOTE\n"
        "1  2024-05-01  150.00  travel    flight\n"
        "1 expense(s), total 150.00\n"
    )


def test_redirecting_list_to_a_file_keeps_plain_output(csv_file, tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"FORCE_COLOR", "NO_COLOR", "TTY_COMPATIBLE"}
    }
    env["PYTHONPATH"] = str(root)

    def expenses(*args, **kwargs):
        if "stdout" not in kwargs:
            kwargs.setdefault("capture_output", True)
            kwargs.setdefault("text", True)
        return subprocess.run(
            [sys.executable, "-m", "expenses", "--file", str(csv_file), *args],
            cwd=root,
            env=env,
            **kwargs,
        )

    assert expenses("add", "150", "--date", "2024-05-01", "--category", "travel").returncode == 0

    target = tmp_path / "list.txt"
    with target.open("wb") as handle:
        assert expenses("list", stdout=handle).returncode == 0

    assert target.read_text() == (
        "#  DATE        AMOUNT  CATEGORY  NOTE\n"
        "1  2024-05-01  150.00  travel\n"
        "1 expense(s), total 150.00\n"
    )


def test_delete_removes_the_numbered_row(run, csv_file):
    run("add", "9.00", "--date", "2024-05-03", "--category", "travel")
    run("add", "4.00", "--date", "2024-05-01", "--category", "coffee", "--note", "latte")
    run("add", "2.50", "--date", "2024-05-02", "--category", "food")

    code, out, err = run("delete", "1")

    assert (code, err) == (0, "")
    assert "Deleted #1: 4.00 on 2024-05-01 (coffee)" in out
    assert csv_file.read_text().splitlines()[1:] == [
        "2024-05-03,9.00,travel,",
        "2024-05-02,2.50,food,",
    ]


def test_delete_updates_what_list_shows(run):
    run("add", "1.00", "--date", "2024-05-01")
    run("add", "2.00", "--date", "2024-05-02")

    run("delete", "2")
    _, out, _ = run("list")

    assert "2024-05-02" not in out
    assert "1 expense(s), total 1.00" in out
    assert out.strip().splitlines()[1].split()[:2] == ["1", "2024-05-01"]


def test_delete_last_expense_empties_the_list(run, csv_file):
    run("add", "5.00", "--date", "2024-05-01")

    code, _, _ = run("delete", "1")
    list_code, out, _ = run("list")

    assert (code, list_code) == (0, 0)
    assert out.strip() == "No expenses found."
    assert csv_file.read_text().splitlines() == ["date,amount,category,note"]


def test_delete_number_out_of_range_is_an_error(run, csv_file):
    run("add", "1.00", "--date", "2024-05-01")
    before = csv_file.read_text()

    code, out, err = run("delete", "7")

    assert (code, out) == (2, "")
    assert "no expense #7" in err
    assert "1-1" in err
    assert csv_file.read_text() == before


def test_delete_from_empty_file_is_an_error(run):
    code, out, err = run("delete", "1")

    assert (code, out) == (2, "")
    assert "no expense #1" in err
    assert "no expenses" in err


@pytest.mark.parametrize("value", ["0", "-1", "two", "1.5"])
def test_delete_rejects_bad_line_numbers(csv_file, capsys, value):
    main(["--file", str(csv_file), "add", "1.00", "--date", "2024-05-01"])
    capsys.readouterr()

    with pytest.raises(SystemExit) as excinfo:
        main(["--file", str(csv_file), "delete", value])

    assert excinfo.value.code == 2
    assert "invalid line number" in capsys.readouterr().err


def test_edit_changes_amount_and_keeps_the_rest(run, csv_file):
    run("add", "9.00", "--date", "2024-05-03", "--category", "travel")
    run("add", "4.00", "--date", "2024-05-01", "--category", "coffee", "--note", "latte")

    # #1 is the oldest expense, added second and stored on the last line.
    code, out, err = run("edit", "1", "--amount", "4.75")

    assert (code, err) == (0, "")
    assert "Edited #1: 4.00 -> 4.75 (2024-05-01)" in out
    assert csv_file.read_text().splitlines()[1:] == [
        "2024-05-03,9.00,travel,",
        "2024-05-01,4.75,coffee,latte",
    ]


def test_edit_changes_category(run, csv_file):
    run("add", "4.00", "--date", "2024-05-01", "--category", "coffee", "--note", "latte")

    code, out, err = run("edit", "1", "--category", "food")

    assert (code, err) == (0, "")
    assert "Edited #1: coffee -> food (2024-05-01)" in out
    assert csv_file.read_text().splitlines()[1] == "2024-05-01,4.00,food,latte"


def test_edit_changes_amount_and_category_together(run, csv_file):
    run("add", "4.00", "--date", "2024-05-01", "--category", "coffee")

    code, out, err = run("edit", "1", "--amount", "6.50", "--category", "Food ")

    assert (code, err) == (0, "")
    assert "Edited #1: 4.00 -> 6.50, coffee -> Food (2024-05-01)" in out
    assert csv_file.read_text().splitlines()[1] == "2024-05-01,6.50,Food,"


def test_edit_normalises_amount_to_cents(run, csv_file):
    run("add", "4.00", "--date", "2024-05-01")

    code, out, _ = run("edit", "1", "--amount", "3")

    assert code == 0
    assert "4.00 -> 3.00" in out
    assert csv_file.read_text().splitlines()[1].startswith("2024-05-01,3.00,")


def test_edit_updates_what_list_and_monthly_total_show(run):
    run("add", "1.00", "--date", "2024-05-01", "--category", "coffee")
    run("add", "2.00", "--date", "2024-05-02", "--category", "coffee")

    run("edit", "2", "--amount", "5.00", "--category", "food")

    _, out, _ = run("list")
    assert "5.00" in out
    assert "2 expense(s), total 6.00" in out
    assert out.strip().splitlines()[2].split()[:4] == ["2", "2024-05-02", "5.00", "food"]

    _, total_out, _ = run("monthly-total", "--month", "2024-05")
    assert total_out.strip() == "2024-05: 6.00 (2 expense(s))"


def test_edit_uses_numbers_from_the_full_history(run, csv_file):
    run("add", "1.00", "--date", "2024-05-01")
    run("add", "2.00", "--date", "2024-06-01")
    run("add", "3.00", "--date", "2024-06-02")

    # #2 is 2024-06-01 even though `list --month 2024-06` starts at it.
    code, _, err = run("edit", "2", "--amount", "9.00")

    assert (code, err) == (0, "")
    assert csv_file.read_text().splitlines()[1:] == [
        "2024-05-01,1.00,other,",
        "2024-06-01,9.00,other,",
        "2024-06-02,3.00,other,",
    ]


def test_edit_keeps_row_numbers_stable(run):
    run("add", "1.00", "--date", "2024-05-01")
    run("add", "2.00", "--date", "2024-05-02")

    run("edit", "1", "--category", "food")

    _, out, _ = run("list")
    assert [line.split()[:2] for line in out.strip().splitlines()[1:3]] == [
        ["1", "2024-05-01"],
        ["2", "2024-05-02"],
    ]


def test_edit_number_out_of_range_is_an_error(run, csv_file):
    run("add", "1.00", "--date", "2024-05-01")
    before = csv_file.read_text()

    code, out, err = run("edit", "7", "--amount", "2.00")

    assert (code, out) == (2, "")
    assert "no expense #7" in err
    assert csv_file.read_text() == before


def test_edit_from_empty_file_is_an_error(run):
    code, out, err = run("edit", "1", "--amount", "2.00")

    assert (code, out) == (2, "")
    assert "no expense #1" in err
    assert "no expenses" in err


def test_edit_without_any_field_is_an_error(run, csv_file):
    run("add", "1.00", "--date", "2024-05-01")
    before = csv_file.read_text()

    code, out, err = run("edit", "1")

    assert (code, out) == (2, "")
    assert "nothing to edit" in err
    assert csv_file.read_text() == before


def test_edit_rejects_bad_amount(run, csv_file):
    run("add", "1.00", "--date", "2024-05-01")
    before = csv_file.read_text()

    code, out, err = run("edit", "1", "--amount", "banana")

    assert (code, out) == (2, "")
    assert "invalid amount" in err
    assert csv_file.read_text() == before


@pytest.mark.parametrize("value", ["0", "-1", "two", "1.5"])
def test_edit_rejects_bad_line_numbers(csv_file, capsys, value):
    main(["--file", str(csv_file), "add", "1.00", "--date", "2024-05-01"])
    capsys.readouterr()

    with pytest.raises(SystemExit) as excinfo:
        main(["--file", str(csv_file), "edit", value, "--amount", "2.00"])

    assert excinfo.value.code == 2
    assert "invalid line number" in capsys.readouterr().err


def test_monthly_total_sums_month(run):
    run("add", "1.25", "--date", "2024-05-01")
    run("add", "2.75", "--date", "2024-05-20")
    run("add", "9.00", "--date", "2024-06-01")

    code, out, _ = run("monthly-total", "--month", "2024-05")

    assert code == 0
    assert out.strip() == "2024-05: 4.00 (2 expense(s))"


def test_monthly_total_defaults_to_current_month(run):
    from datetime import date

    run("add", "5.00")

    code, out, _ = run("monthly-total")

    assert code == 0
    assert out.strip() == f"{date.today():%Y-%m}: 5.00 (1 expense(s))"


def test_monthly_total_for_empty_month(run):
    code, out, _ = run("monthly-total", "--month", "1999-01")
    assert code == 0
    assert out.strip() == "1999-01: 0.00 (0 expense(s))"


def test_file_can_come_from_env(tmp_path, monkeypatch, capsys):
    target = tmp_path / "env.csv"
    monkeypatch.setenv(ENV_FILE, str(target))

    assert main(["add", "1.00", "--date", "2024-05-01"]) == 0
    assert target.exists()


def test_missing_command_is_a_usage_error(csv_file):
    with pytest.raises(SystemExit) as excinfo:
        main(["--file", str(csv_file)])
    assert excinfo.value.code == 2


def test_malformed_csv_surfaces_error(tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("date,amount,category,note\n2024-05-01,not-money,,x\n")

    code = main(["--file", str(bad), "list"])
    err = capsys.readouterr().err

    assert code == 2
    assert "invalid amount" in err


def test_import_maps_bank_columns_and_reports_imported_rows(run, csv_file, tmp_path):
    statement = tmp_path / "bank.csv"
    statement.write_text(
        "Txn Date,Debit,Description\n"
        "2024-05-01,4.50,COFFEE SHOP\n"
        "2024-05-02,12.00,GROCERY STORE\n"
    )

    code, out, err = run("import", str(statement))

    assert (code, err) == (0, "")
    assert out.strip() == "Imported 2 expense(s)"
    assert [
        (expense.date.isoformat(), f"{expense.amount:.2f}", expense.category, expense.note)
        for expense in storage.load_expenses(csv_file)
    ] == [
        ("2024-05-01", "4.50", "other", "COFFEE SHOP"),
        ("2024-05-02", "12.00", "other", "GROCERY STORE"),
    ]


def test_import_twice_skips_duplicates(run, csv_file, tmp_path):
    statement = tmp_path / "bank.csv"
    statement.write_text(
        "Txn Date,Debit,Description\n"
        "2024-05-01,4.50,COFFEE SHOP\n"
        "2024-05-02,12.00,GROCERY STORE\n"
    )

    run("import", str(statement))
    code, out, err = run("import", str(statement))

    assert (code, err) == (0, "")
    assert out.strip() == "Imported 0 expense(s), skipped 2 duplicate(s)"
    assert len(storage.load_expenses(csv_file)) == 2


def test_import_reports_ignored_non_expense_rows(run, csv_file, tmp_path):
    statement = tmp_path / "bank.csv"
    statement.write_text(
        "Txn Date,Debit,Description\n"
        "2024-05-01,4.50,COFFEE SHOP\n"
        "2024-05-02,,CARD PAYMENT\n"
    )

    code, out, err = run("import", str(statement))

    assert (code, err) == (0, "")
    assert out.strip() == (
        "Imported 1 expense(s), ignored 1 row(s) with no positive amount"
    )
    assert [expense.note for expense in storage.load_expenses(csv_file)] == [
        "COFFEE SHOP"
    ]


def test_import_honours_custom_columns_and_date_format(run, csv_file, tmp_path):
    statement = tmp_path / "bank.csv"
    statement.write_text("When,Value,What,Kind\n05/01/2024,4.50,Latte,Coffee\n")

    code, out, err = run(
        "import",
        str(statement),
        "--date-column",
        "When",
        "--amount-column",
        "Value",
        "--description-column",
        "What",
        "--category-column",
        "Kind",
        "--date-format",
        "%m/%d/%Y",
    )

    assert (code, err) == (0, "")
    assert out.strip() == "Imported 1 expense(s)"
    assert storage.load_expenses(csv_file) == [
        storage.Expense(
            date=date(2024, 5, 1),
            amount=Decimal("4.50"),
            category="Coffee",
            note="Latte",
        )
    ]


def test_import_bad_row_leaves_existing_file_unchanged(run, csv_file, tmp_path):
    run("add", "1.00", "--date", "2024-05-01")
    before = csv_file.read_text()
    statement = tmp_path / "bank.csv"
    statement.write_text(
        "Txn Date,Debit,Description\n"
        "2024-05-02,2.00,OK\n"
        "2024-05-03,not-money,BAD\n"
    )

    code, out, err = run("import", str(statement))

    assert code == 2
    assert out == ""
    assert "bank.csv:3: invalid amount" in err
    assert csv_file.read_text() == before


def test_import_missing_required_column_is_an_error(run, csv_file, tmp_path):
    statement = tmp_path / "bank.csv"
    statement.write_text("Txn Date,Description\n2024-05-01,LATTE\n")

    code, _, err = run("import", str(statement))

    assert code == 2
    assert "no amount column" in err
    assert not csv_file.exists()
