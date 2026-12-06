"""Tests for the CSV layer."""

from datetime import date
from decimal import Decimal

import pytest

from expenses import storage
from expenses.storage import Expense, ExpenseError


def make_expense(day="2024-05-01", amount="4.50", category="coffee", note=""):
    return Expense(date=date.fromisoformat(day), amount=Decimal(amount), category=category, note=note)


def test_load_missing_file_returns_empty(tmp_path):
    assert storage.load_expenses(tmp_path / "nope.csv") == []


def test_add_then_load_roundtrip(tmp_path):
    path = tmp_path / "expenses.csv"
    expense = make_expense(note="flat white")

    storage.add_expense(path, expense)

    assert storage.load_expenses(path) == [expense]
    assert path.read_text().splitlines()[0] == "date,amount,category,note"


def test_header_written_only_once(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.add_expense(path, make_expense())
    storage.add_expense(path, make_expense(day="2024-05-02"))

    lines = path.read_text().splitlines()
    assert lines.count("date,amount,category,note") == 1
    assert len(lines) == 3


def test_add_creates_parent_directories(tmp_path):
    path = tmp_path / "nested" / "dir" / "expenses.csv"
    storage.add_expense(path, make_expense())
    assert path.exists()


def test_amounts_are_stored_with_two_decimals(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.add_expense(path, make_expense(amount="3"))
    assert storage.load_expenses(path)[0].amount == Decimal("3.00")


def test_parse_amount_normalises_to_cents():
    assert storage.parse_amount("3") == Decimal("3.00")
    assert storage.parse_amount("1.005") == Decimal("1.00")


@pytest.mark.parametrize("value", ["0", "-2", "abc", "NaN", "Infinity"])
def test_parse_amount_rejects_invalid_values(value):
    with pytest.raises(ExpenseError):
        storage.parse_amount(value)


@pytest.mark.parametrize("value", ["2024-13-01", "01/05/2024", ""])
def test_parse_date_rejects_invalid_values(value):
    with pytest.raises(ExpenseError):
        storage.parse_date(value)


@pytest.mark.parametrize("value", ["2024-13", "2024-5", "May 2024", ""])
def test_parse_month_rejects_invalid_values(value):
    with pytest.raises(ExpenseError):
        storage.parse_month(value)


def test_parse_month_accepts_valid_value():
    assert storage.parse_month("2024-05") == "2024-05"


def test_save_expenses_replaces_contents_with_header(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.add_expense(path, make_expense(day="2024-05-01"))
    storage.add_expense(path, make_expense(day="2024-05-02"))

    replacement = [make_expense(day="2024-07-04", amount="9.99", category="food", note="bbq")]
    storage.save_expenses(path, replacement)

    assert storage.load_expenses(path) == replacement
    assert path.read_text() == "date,amount,category,note\n2024-07-04,9.99,food,bbq\n"


def test_save_expenses_with_no_rows_writes_header_only(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.save_expenses(path, [])

    assert path.read_text() == "date,amount,category,note\n"
    assert storage.load_expenses(path) == []


def test_save_expenses_leaves_no_temp_files_behind(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.save_expenses(path, [make_expense()])
    storage.save_expenses(path, [])

    assert [entry.name for entry in tmp_path.iterdir()] == ["expenses.csv"]


def test_numbered_expenses_counts_oldest_first():
    late = make_expense("2024-05-02", "1.00")
    early = make_expense("2024-05-01", "2.00")

    assert storage.numbered_expenses([late, early]) == [(1, early), (2, late)]


def test_delete_expense_removes_the_numbered_row(tmp_path):
    path = tmp_path / "expenses.csv"
    expenses = [
        make_expense("2024-05-03", "3.00", category="travel"),
        make_expense("2024-05-01", "1.00"),
        make_expense("2024-05-02", "2.00"),
    ]
    for expense in expenses:
        storage.add_expense(path, expense)

    removed = storage.delete_expense(path, 1)

    assert removed == expenses[1]
    assert storage.load_expenses(path) == [expenses[0], expenses[2]]


def test_delete_expense_picks_row_by_position_not_by_value(tmp_path):
    path = tmp_path / "expenses.csv"
    first = make_expense("2024-05-01", "1.00")
    second = make_expense("2024-05-01", "2.00")
    for expense in (first, second):
        storage.add_expense(path, expense)

    assert storage.delete_expense(path, 1) == first
    assert storage.load_expenses(path) == [second]


def test_delete_expense_of_last_row_leaves_empty_history(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.add_expense(path, make_expense())

    storage.delete_expense(path, 1)

    assert storage.load_expenses(path) == []


@pytest.mark.parametrize("number", [0, -1, 3])
def test_delete_expense_rejects_numbers_out_of_range(tmp_path, number):
    path = tmp_path / "expenses.csv"
    storage.add_expense(path, make_expense(day="2024-05-01"))
    storage.add_expense(path, make_expense(day="2024-05-02"))
    before = path.read_text()

    with pytest.raises(ExpenseError, match=f"no expense #{number}"):
        storage.delete_expense(path, number)

    assert path.read_text() == before


def test_delete_expense_on_missing_file_raises(tmp_path):
    with pytest.raises(ExpenseError, match="there are no expenses"):
        storage.delete_expense(tmp_path / "nope.csv", 1)


def test_edit_expense_changes_amount_only(tmp_path):
    path = tmp_path / "expenses.csv"
    expense = make_expense("2024-05-01", "4.50", category="coffee", note="latte")
    storage.add_expense(path, expense)

    before, after = storage.edit_expense(path, 1, amount=Decimal("5.00"))

    assert before == expense
    assert after == make_expense("2024-05-01", "5.00", category="coffee", note="latte")
    assert storage.load_expenses(path) == [after]


def test_edit_expense_changes_category_only(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.add_expense(path, make_expense("2024-05-01", "4.50", category="coffee", note="latte"))

    _, after = storage.edit_expense(path, 1, category="food")

    assert after == make_expense("2024-05-01", "4.50", category="food", note="latte")
    assert storage.load_expenses(path) == [after]


def test_edit_expense_changes_amount_and_category(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.add_expense(path, make_expense("2024-05-01", "4.50", category="coffee", note="latte"))

    _, after = storage.edit_expense(path, 1, amount=Decimal("7.25"), category="food")

    assert after == make_expense("2024-05-01", "7.25", category="food", note="latte")


def test_edit_expense_uses_the_numbered_row_and_keeps_file_order(tmp_path):
    path = tmp_path / "expenses.csv"
    expenses = [
        make_expense("2024-05-03", "3.00", category="travel"),
        make_expense("2024-05-01", "1.00"),
        make_expense("2024-05-02", "2.00"),
    ]
    for expense in expenses:
        storage.add_expense(path, expense)

    # #1 is the oldest row, which is the third line of the file.
    before, after = storage.edit_expense(path, 1, category="food")

    assert before == expenses[1]
    assert storage.load_expenses(path) == [expenses[0], after, expenses[2]]
    assert path.read_text().splitlines()[1:] == [
        "2024-05-03,3.00,travel,",
        "2024-05-01,1.00,food,",
        "2024-05-02,2.00,coffee,",
    ]


def test_edit_expense_targets_one_of_two_identical_rows(tmp_path):
    path = tmp_path / "expenses.csv"
    twin = make_expense("2024-05-01", "1.00")
    storage.add_expense(path, twin)
    storage.add_expense(path, twin)

    storage.edit_expense(path, 2, amount=Decimal("9.00"))

    assert storage.load_expenses(path) == [twin, make_expense("2024-05-01", "9.00")]


def test_edit_expense_without_changes_raises_and_leaves_file_alone(tmp_path):
    path = tmp_path / "expenses.csv"
    storage.add_expense(path, make_expense())
    before = path.read_text()

    with pytest.raises(ExpenseError, match="nothing to edit"):
        storage.edit_expense(path, 1)

    assert path.read_text() == before


@pytest.mark.parametrize("number", [0, -1, 3])
def test_edit_expense_rejects_numbers_out_of_range(tmp_path, number):
    path = tmp_path / "expenses.csv"
    storage.add_expense(path, make_expense(day="2024-05-01"))
    storage.add_expense(path, make_expense(day="2024-05-02"))
    before = path.read_text()

    with pytest.raises(ExpenseError, match=f"no expense #{number}"):
        storage.edit_expense(path, number, amount=Decimal("5.00"))

    assert path.read_text() == before


def test_edit_expense_on_missing_file_raises(tmp_path):
    with pytest.raises(ExpenseError, match="there are no expenses"):
        storage.edit_expense(tmp_path / "nope.csv", 1, amount=Decimal("5.00"))


def test_load_reports_line_number_for_bad_rows(tmp_path):
    path = tmp_path / "expenses.csv"
    path.write_text(
        "date,amount,category,note\n"
        "2024-05-01,4.50,coffee,ok\n"
        "not-a-date,1.00,coffee,bad\n"
    )
    with pytest.raises(ExpenseError, match=r":3:"):
        storage.load_expenses(path)


def test_load_rejects_wrong_header(tmp_path):
    path = tmp_path / "expenses.csv"
    path.write_text("when,how much\n2024-05-01,4.50\n")
    with pytest.raises(ExpenseError, match="expected header"):
        storage.load_expenses(path)


def test_monthly_total_sums_only_requested_month():
    expenses = [
        make_expense("2024-05-01", "4.50"),
        make_expense("2024-05-31", "10.25"),
        make_expense("2024-06-01", "99.00"),
    ]
    total, count = storage.monthly_total(expenses, "2024-05")
    assert (total, count) == (Decimal("14.75"), 2)


def test_monthly_total_empty_month_is_zero():
    assert storage.monthly_total([], "2024-05") == (Decimal("0.00"), 0)


def test_money_sums_avoid_float_drift():
    expenses = [make_expense(amount="0.10") for _ in range(3)]
    total, _ = storage.monthly_total(expenses, "2024-05")
    assert total == Decimal("0.30")


def test_sort_expenses_is_oldest_first_and_stable():
    a = make_expense("2024-05-02", "1.00")
    b = make_expense("2024-05-01", "2.00")
    c = make_expense("2024-05-02", "3.00")
    assert storage.sort_expenses([a, b, c]) == [b, a, c]


def test_resolve_path_prefers_flag_then_env_then_default(tmp_path, monkeypatch):
    monkeypatch.setenv(storage.ENV_FILE, "/tmp/from-env.csv")
    assert storage.resolve_path("flag.csv") == storage.Path("flag.csv")
    assert storage.resolve_path(None) == storage.Path("/tmp/from-env.csv")
    monkeypatch.delenv(storage.ENV_FILE)
    assert storage.resolve_path(None) == storage.Path(storage.DEFAULT_FILE)
