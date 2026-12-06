"""CSV persistence and money helpers for the expense tracker."""

from __future__ import annotations

import csv
import os
import tempfile
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable, Sequence

FIELDS = ("date", "amount", "category", "note")
DEFAULT_FILE = "expenses.csv"
ENV_FILE = "EXPENSES_FILE"


class ExpenseError(Exception):
    """Raised for invalid expense data or malformed CSV files."""


@dataclass(frozen=True)
class Expense:
    """A single expense, with the amount kept as a Decimal."""

    date: date
    amount: Decimal
    category: str = "general"
    note: str = ""

    @property
    def month(self) -> str:
        """Return the ISO year-month, e.g. ``2024-05``."""
        return self.date.strftime("%Y-%m")

    def as_row(self) -> dict[str, str]:
        return {
            "date": self.date.isoformat(),
            "amount": f"{self.amount:.2f}",
            "category": self.category,
            "note": self.note,
        }


def parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ExpenseError(f"invalid date {value!r}, expected YYYY-MM-DD") from exc


def parse_month(value: str) -> str:
    """Validate an ISO year-month string (``YYYY-MM``)."""
    try:
        parsed = date.fromisoformat(f"{value}-01")
    except ValueError as exc:
        raise ExpenseError(f"invalid month {value!r}, expected YYYY-MM") from exc
    return parsed.strftime("%Y-%m")


def parse_amount(value: str) -> Decimal:
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise ExpenseError(f"invalid amount {value!r}") from exc
    if not amount.is_finite():
        raise ExpenseError(f"invalid amount {value!r}")
    if amount <= 0:
        raise ExpenseError("amount must be greater than zero")
    # Normalise to cents so sums and output stay predictable.
    return amount.quantize(Decimal("0.01"))


def resolve_path(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Pick the CSV path from the flag, then the environment, then the default."""
    if explicit:
        return Path(explicit).expanduser()
    return Path(os.environ.get(ENV_FILE, DEFAULT_FILE)).expanduser()


def load_expenses(path: Path) -> list[Expense]:
    """Read all expenses from ``path``; a missing file means no expenses."""
    if not path.exists():
        return []

    expenses: list[Expense] = []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != list(FIELDS):
            raise ExpenseError(
                f"{path}: expected header {','.join(FIELDS)}, "
                f"found {','.join(reader.fieldnames or []) or 'nothing'}"
            )
        for row_number, row in enumerate(reader, start=2):
            try:
                expenses.append(
                    Expense(
                        date=parse_date(row["date"]),
                        amount=parse_amount(row["amount"]),
                        category=(row["category"] or "general").strip(),
                        note=(row["note"] or "").strip(),
                    )
                )
            except (ExpenseError, KeyError, AttributeError) as exc:
                raise ExpenseError(f"{path}:{row_number}: {exc}") from exc
    return expenses


def add_expense(path: Path, expense: Expense) -> None:
    """Append one expense, writing the header on first use."""
    needs_header = not path.exists() or path.stat().st_size == 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(FIELDS))
        if needs_header:
            writer.writeheader()
        writer.writerow(expense.as_row())


def save_expenses(path: Path, expenses: Sequence[Expense]) -> None:
    """Replace the file's contents with ``expenses``, header included.

    The rows are written to a temporary file next to ``path`` and moved into
    place, so an interrupted write cannot truncate the existing history.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle_fd, temp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f"{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(handle_fd, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(FIELDS))
            writer.writeheader()
            for expense in expenses:
                writer.writerow(expense.as_row())
        if path.exists():
            # Keep the original permissions instead of mkstemp's 0600.
            os.chmod(temp_name, path.stat().st_mode & 0o777)
        os.replace(temp_name, path)
    except BaseException:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


def numbered_expenses(expenses: Iterable[Expense]) -> list[tuple[int, Expense]]:
    """Pair each expense with the number ``list`` shows for it, oldest first."""
    return list(enumerate(sort_expenses(list(expenses)), start=1))


def _pick_numbered(ordered: Sequence[Expense], number: int) -> Expense:
    """Return the expense ``list`` shows as ``number`` from oldest-first ``ordered``."""
    if not 1 <= number <= len(ordered):
        if not ordered:
            raise ExpenseError(f"no expense #{number}: there are no expenses")
        raise ExpenseError(
            f"no expense #{number}: choose 1-{len(ordered)} ({len(ordered)} expense(s))"
        )
    return ordered[number - 1]


def delete_expense(path: Path, number: int) -> Expense:
    """Delete the expense ``list`` shows as ``number`` and return it."""
    expenses = load_expenses(path)
    target = _pick_numbered(sort_expenses(expenses), number)

    index = next(i for i, expense in enumerate(expenses) if expense is target)
    del expenses[index]
    save_expenses(path, expenses)
    return target


def edit_expense(
    path: Path,
    number: int,
    *,
    amount: Decimal | None = None,
    category: str | None = None,
) -> tuple[Expense, Expense]:
    """Change the amount and/or category of expense ``number``.

    Returns ``(before, after)``. Fields left as ``None`` keep their old value
    and the row keeps its position in the file, so numbers don't shift.
    """
    if amount is None and category is None:
        raise ExpenseError("nothing to edit: pass a new amount and/or category")

    expenses = load_expenses(path)
    target = _pick_numbered(sort_expenses(expenses), number)

    updated = replace(
        target,
        amount=target.amount if amount is None else amount,
        category=target.category if category is None else category,
    )
    index = next(i for i, expense in enumerate(expenses) if expense is target)
    expenses[index] = updated
    save_expenses(path, expenses)
    return target, updated


def filter_month(expenses: Iterable[Expense], month: str | None) -> list[Expense]:
    if month is None:
        return list(expenses)
    return [expense for expense in expenses if expense.month == month]


def monthly_total(expenses: Iterable[Expense], month: str) -> tuple[Decimal, int]:
    """Return the total and count of expenses in ``month``."""
    selected = filter_month(expenses, month)
    return sum((e.amount for e in selected), Decimal("0.00")), len(selected)


def sort_expenses(expenses: Sequence[Expense]) -> list[Expense]:
    """Oldest first; ties keep their file order."""
    return sorted(expenses, key=lambda expense: expense.date)
