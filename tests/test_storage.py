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
