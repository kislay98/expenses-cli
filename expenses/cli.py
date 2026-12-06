"""Command-line interface for the expense tracker."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from . import storage
from .storage import Expense, ExpenseError


def _line_number(value: str) -> int:
    """argparse type for the ``delete``/``edit`` row number."""
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid line number {value!r}") from exc
    if number < 1:
        raise argparse.ArgumentTypeError(f"invalid line number {value!r}, expected 1 or greater")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="expenses",
        description="Track daily expenses in a CSV file.",
    )
    parser.add_argument(
        "--file",
        metavar="PATH",
        help=f"CSV file to use (default: ${storage.ENV_FILE} or {storage.DEFAULT_FILE})",
    )
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    add = subparsers.add_parser("add", help="record a new expense")
    add.add_argument("amount", help="amount spent, e.g. 4.50")
    add.add_argument("--date", default=None, help="date (YYYY-MM-DD), default today")
    add.add_argument("--category", default="general", help="category, default 'general'")
    add.add_argument("--note", default="", help="free-text note")

    list_cmd = subparsers.add_parser("list", help="list expenses, oldest first")
    list_cmd.add_argument("--month", default=None, help="only show YYYY-MM")

    delete = subparsers.add_parser("delete", help="remove the expense with the given line number")
    delete.add_argument(
        "number",
        type=_line_number,
        metavar="NUMBER",
        help="number shown by list, e.g. 3",
    )

    edit = subparsers.add_parser(
        "edit", help="change the amount or category of the expense with the given line number"
    )
    edit.add_argument(
        "number",
        type=_line_number,
        metavar="NUMBER",
        help="number shown by list, e.g. 3",
    )
    edit.add_argument("--amount", default=None, help="new amount, e.g. 4.50")
    edit.add_argument("--category", default=None, help="new category")

    total = subparsers.add_parser("monthly-total", help="sum expenses for one month")
    total.add_argument("--month", default=None, help="month (YYYY-MM), default this month")

    return parser


def _cmd_add(args: argparse.Namespace, path: Path) -> int:
    expense = Expense(
        date=storage.parse_date(args.date) if args.date else date.today(),
        amount=storage.parse_amount(args.amount),
        category=args.category.strip() or "general",
        note=args.note.strip(),
    )
    storage.add_expense(path, expense)
    print(f"Added {expense.amount:.2f} on {expense.date.isoformat()} ({expense.category})")
    return 0


def _cmd_list(args: argparse.Namespace, path: Path) -> int:
    month = storage.parse_month(args.month) if args.month else None
    numbered = storage.numbered_expenses(storage.load_expenses(path))
    # Numbers come from the full history, so they stay valid for `delete` and
    # `edit` even when this listing is filtered by month.
    selected = [(number, e) for number, e in numbered if month is None or e.month == month]
    if not selected:
        print("No expenses found.")
        return 0

    rows = [
        (
            str(number),
            expense.date.isoformat(),
            f"{expense.amount:.2f}",
            expense.category,
            expense.note,
        )
        for number, expense in selected
    ]
    headers = ("#", "DATE", "AMOUNT", "CATEGORY", "NOTE")
    widths = [max(len(row[i]) for row in (*rows, headers)) for i in range(len(headers))]

    def render(row: Sequence[str]) -> str:
        cells = []
        for i, (cell, width) in enumerate(zip(row, widths)):
            if i == len(headers) - 1:
                cells.append(cell)
            elif i == 0:
                cells.append(f"{cell:>{width}}")
            else:
                cells.append(f"{cell:<{width}}")
        return "  ".join(cells).rstrip()

    print(render(headers))
    for row in rows:
        print(render(row))
    total = sum((expense.amount for _, expense in selected), Decimal("0.00"))
    print(f"{len(selected)} expense(s), total {total:.2f}")
    return 0


def _cmd_delete(args: argparse.Namespace, path: Path) -> int:
    expense = storage.delete_expense(path, args.number)
    print(
        f"Deleted #{args.number}: {expense.amount:.2f} on "
        f"{expense.date.isoformat()} ({expense.category})"
    )
    return 0


def _cmd_edit(args: argparse.Namespace, path: Path) -> int:
    if args.amount is None and args.category is None:
        raise ExpenseError("nothing to edit: pass --amount and/or --category")

    amount = storage.parse_amount(args.amount) if args.amount is not None else None
    category = None
    if args.category is not None:
        category = args.category.strip()
        if not category:
            raise ExpenseError("category must not be empty")

    before, after = storage.edit_expense(path, args.number, amount=amount, category=category)

    changes = []
    if after.amount != before.amount:
        changes.append(f"{before.amount:.2f} -> {after.amount:.2f}")
    if after.category != before.category:
        changes.append(f"{before.category} -> {after.category}")
    print(f"Edited #{args.number}: {', '.join(changes)} ({after.date.isoformat()})")
    return 0


def _cmd_monthly_total(args: argparse.Namespace, path: Path) -> int:
    month = storage.parse_month(args.month) if args.month else date.today().strftime("%Y-%m")
    total, count = storage.monthly_total(storage.load_expenses(path), month)
    print(f"{month}: {total:.2f} ({count} expense(s))")
    return 0


COMMANDS = {
    "add": _cmd_add,
    "list": _cmd_list,
    "delete": _cmd_delete,
    "edit": _cmd_edit,
    "monthly-total": _cmd_monthly_total,
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    path = storage.resolve_path(args.file)
    try:
        return COMMANDS[args.command](args, path)
    except ExpenseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
