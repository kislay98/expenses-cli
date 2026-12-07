"""CSV persistence and money helpers for the expense tracker."""

from __future__ import annotations

import csv
import os
import tempfile
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable, Sequence

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

FIELDS = ("date", "amount", "category", "note")
DEFAULT_FILE = "expenses.csv"
ENV_FILE = "EXPENSES_FILE"
EXPORT_SHEET = "Expenses"
EXPORT_HEADERS = ("Date", "Amount", "Category", "Note")

# Column names commonly used by bank statements. Matching is case-insensitive
# and ignores extra whitespace, so "Txn Date" and "txn  date" both work.
STATEMENT_DATE_COLUMNS = (
    "date",
    "txn date",
    "transaction date",
    "posted date",
    "post date",
    "value date",
    "booking date",
)
STATEMENT_AMOUNT_COLUMNS = (
    "debit",
    "debit amount",
    "withdrawal",
    "withdrawals",
    "paid out",
    "money out",
    "transaction amount",
    "amount",
)
STATEMENT_DESCRIPTION_COLUMNS = (
    "description",
    "transaction description",
    "memo",
    "narrative",
    "details",
    "payee",
    "note",
)
STATEMENT_CATEGORY_COLUMNS = ("category", "expense category")


class ExpenseError(Exception):
    """Raised for invalid expense data or malformed CSV files."""


@dataclass(frozen=True)
class Expense:
    """A single expense, with the amount kept as a Decimal."""

    date: date
    amount: Decimal
    category: str = "other"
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


@dataclass(frozen=True)
class ImportResult:
    """What one bank-statement import did."""

    imported: list[Expense]
    duplicates: int = 0
    ignored: int = 0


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
                        category=(row["category"] or "other").strip(),
                        note=row["note"] or "",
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


def _save_workbook(workbook: Workbook, destination: Path) -> None:
    """Write ``workbook`` to ``destination`` via a temporary file."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle_fd, temp_name = tempfile.mkstemp(
        dir=str(destination.parent), prefix=f"{destination.name}.", suffix=".xlsx"
    )
    os.close(handle_fd)
    try:
        workbook.save(temp_name)
        if destination.exists():
            # Keep the original permissions instead of mkstemp's 0600.
            os.chmod(temp_name, destination.stat().st_mode & 0o777)
        os.replace(temp_name, destination)
    except BaseException:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


def export_expenses(
    path: Path, destination: Path, *, month: str | None = None
) -> int:
    """Write expenses from ``path`` to an Excel ``.xlsx`` workbook.

    Rows are ordered oldest first, like ``list``. ``month`` (``YYYY-MM``)
    limits the export to one month. Returns the number of exported expenses.
    The sheet has a header row, dates as real Excel dates, numeric amounts
    displayed with two decimals, and the category and note text.
    """
    expenses = sort_expenses(filter_month(load_expenses(path), month))

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = EXPORT_SHEET
    sheet.append(EXPORT_HEADERS)

    header_fill = PatternFill("solid", fgColor="D9E1F2")
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = header_fill

    for expense in expenses:
        sheet.append(
            [
                expense.date,
                float(expense.amount),
                expense.category,
                expense.note,
            ]
        )
        row = sheet.max_row
        sheet.cell(row=row, column=1).number_format = "yyyy-mm-dd"
        sheet.cell(row=row, column=2).number_format = "0.00"

    for column, width in {"A": 12, "B": 12, "C": 16, "D": 50}.items():
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    if expenses:
        sheet.auto_filter.ref = sheet.dimensions

    _save_workbook(workbook, destination)
    return len(expenses)


def _normalise_header(value: str) -> str:
    return " ".join(value.strip().casefold().split())


def _statement_column(
    fieldnames: Sequence[str],
    aliases: Sequence[str],
    explicit: str | None,
    kind: str,
    *,
    required: bool,
) -> str | None:
    """Find the statement column for one of our fields."""
    available = {
        _normalise_header(name): name for name in fieldnames if name is not None
    }
    if explicit is not None:
        found = available.get(_normalise_header(explicit))
        if found is None:
            names = ", ".join(repr(name) for name in fieldnames) or "nothing"
            raise ExpenseError(
                f"{kind} column {explicit!r} not found in statement header ({names})"
            )
        return found

    for alias in aliases:
        found = available.get(alias)
        if found is not None:
            return found

    if required:
        tried = ", ".join(repr(alias) for alias in aliases)
        raise ExpenseError(
            f"statement has no {kind} column (looked for {tried}); "
            f"pass --{kind}-column NAME"
        )
    return None


def _parse_statement_amount(value: str) -> Decimal | None:
    """Parse an amount from a statement, or return None for non-expense rows.

    Blank, zero and negative amounts are money coming in (or a credit card
    payment), so they are ignored rather than imported as expenses. Currency
    symbols, thousands separators and accounting-style parentheses work.
    """
    text = value.strip()
    if not text:
        return None

    negative = len(text) >= 2 and text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    for symbol in ("$", "£", "€", "¥"):
        text = text.replace(symbol, "")
    text = text.replace(",", "").replace(" ", "").strip()
    if not text:
        raise ExpenseError(f"invalid amount {value!r}")
    if negative:
        text = f"-{text}"

    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ExpenseError(f"invalid amount {value!r}") from exc
    if not amount.is_finite():
        raise ExpenseError(f"invalid amount {value!r}")
    if amount <= 0:
        return None
    return amount.quantize(Decimal("0.01"))


def _parse_statement_date(value: str, date_format: str | None) -> date:
    text = value.strip()
    if not text:
        raise ExpenseError("missing date")
    if date_format is None:
        return parse_date(text)
    try:
        return datetime.strptime(text, date_format).date()
    except ValueError as exc:
        raise ExpenseError(
            f"invalid date {value!r} for format {date_format!r}"
        ) from exc


def import_expenses(
    path: Path,
    source: Path,
    *,
    date_column: str | None = None,
    amount_column: str | None = None,
    description_column: str | None = None,
    category_column: str | None = None,
    date_format: str | None = None,
) -> ImportResult:
    """Import expenses from a bank statement CSV into ``path``.

    Columns are matched by common bank-statement names, or explicitly by the
    ``*_column`` arguments. A row is a duplicate when its date, amount and
    description match an existing expense or an earlier row in the statement;
    category is ignored so re-importing after re-categorising still skips it.
    Rows with no positive amount are counted as ignored. Nothing is written
    unless every expense row parses successfully.
    """
    existing = load_expenses(path)
    seen = {(expense.date, expense.amount, expense.note) for expense in existing}
    imported: list[Expense] = []
    duplicates = 0
    ignored = 0

    with source.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames
        if not fieldnames:
            raise ExpenseError(f"{source}: expected a header row")

        date_name = _statement_column(
            fieldnames, STATEMENT_DATE_COLUMNS, date_column, "date", required=True
        )
        amount_name = _statement_column(
            fieldnames, STATEMENT_AMOUNT_COLUMNS, amount_column, "amount", required=True
        )
        description_name = _statement_column(
            fieldnames,
            STATEMENT_DESCRIPTION_COLUMNS,
            description_column,
            "description",
            required=False,
        )
        category_name = _statement_column(
            fieldnames,
            STATEMENT_CATEGORY_COLUMNS,
            category_column,
            "category",
            required=False,
        )

        for row_number, row in enumerate(reader, start=2):
            try:
                amount = _parse_statement_amount(row.get(amount_name) or "")
                if amount is None:
                    ignored += 1
                    continue
                expense_date = _parse_statement_date(
                    row.get(date_name) or "", date_format
                )
                note = (row.get(description_name) or "") if description_name else ""
                category = (
                    (row.get(category_name) or "").strip() if category_name else ""
                )
                expense = Expense(
                    date=expense_date,
                    amount=amount,
                    category=category or "other",
                    note=note,
                )
            except ExpenseError as exc:
                raise ExpenseError(f"{source}:{row_number}: {exc}") from exc

            key = (expense.date, expense.amount, expense.note)
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            imported.append(expense)

    if imported:
        save_expenses(path, [*existing, *imported])
    return ImportResult(imported=imported, duplicates=duplicates, ignored=ignored)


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


def monthly_totals(expenses: Iterable[Expense]) -> list[tuple[str, Decimal]]:
    """Sum ``expenses`` per calendar month, oldest month first.

    Months with no expenses are absent, and each returned amount is a
    ``Decimal`` so no precision is lost on the way to the chart.
    """
    totals: dict[str, Decimal] = {}
    for expense in expenses:
        totals[expense.month] = (
            totals.get(expense.month, Decimal("0.00")) + expense.amount
        )
    return sorted(totals.items())


def sort_expenses(expenses: Sequence[Expense]) -> list[Expense]:
    """Oldest first; ties keep their file order."""
    return sorted(expenses, key=lambda expense: expense.date)
