"""Command-line interface for the expense tracker."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from rich.console import Console
from rich.text import Text

from . import chart, storage
from .storage import Expense, ExpenseError

# Amounts above this are shown in red by `list` (when writing to a terminal).
AMOUNT_RED_ABOVE = Decimal("100")
AMOUNT_STYLE = "red"
HEADER_STYLE = "bold"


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
    add.add_argument("--category", default="other", help="category, default 'other'")
    add.add_argument("--note", default="", help="free-text note")

    import_cmd = subparsers.add_parser(
        "import", help="import expenses from a bank statement CSV"
    )
    import_cmd.add_argument("source", metavar="PATH", help="bank statement CSV to read")
    import_cmd.add_argument(
        "--date-column",
        default=None,
        help="date column name (default: common names such as 'Txn Date')",
    )
    import_cmd.add_argument(
        "--amount-column",
        default=None,
        help="amount column name (default: common names such as 'Debit')",
    )
    import_cmd.add_argument(
        "--description-column",
        default=None,
        help="description column name (default: common names such as 'Description')",
    )
    import_cmd.add_argument(
        "--category-column",
        default=None,
        help="optional category column name",
    )
    import_cmd.add_argument(
        "--date-format",
        default=None,
        help="strptime format for dates, e.g. %%m/%%d/%%Y (default: YYYY-MM-DD)",
    )

    list_cmd = subparsers.add_parser("list", help="list expenses, oldest first")
    list_cmd.add_argument("--month", default=None, help="only show YYYY-MM")

    export_cmd = subparsers.add_parser(
        "export", help="export expenses to an Excel .xlsx file"
    )
    export_cmd.add_argument(
        "destination", metavar="PATH", help="output Excel file, e.g. expenses.xlsx"
    )
    export_cmd.add_argument(
        "--month", default=None, help="only export YYYY-MM"
    )

    chart_cmd = subparsers.add_parser(
        "chart", help="save a bar chart of monthly totals as a PNG"
    )
    chart_cmd.add_argument(
        "destination",
        nargs="?",
        default="chart.png",
        metavar="PATH",
        help="output PNG file, default chart.png",
    )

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


def _row_segments(
    cells: Sequence[str], *, red_at: int | None = None
) -> list[tuple[str, str | None]]:
    """Turn aligned cells into ``(text, style)`` segments separated by two spaces."""
    segments: list[tuple[str, str | None]] = []
    last = len(cells) - 1
    for i, cell in enumerate(cells):
        text = cell if i == last else f"{cell}  "
        segments.append((text, AMOUNT_STYLE if i == red_at else None))
    return segments


def _print_segments(
    console: Console,
    segments: Sequence[tuple[str, str | None]],
    *,
    styled: bool,
    style: str | None = None,
) -> None:
    """Print one line of ``segments`` as plain text unless colour is wanted.

    Pipes and file redirection get the same plain text as before, so scripts
    that parse `list` don't have to strip escape codes.
    """
    if not styled:
        print("".join(text for text, _ in segments).rstrip())
        return
    line = Text(style=style)
    for text, cell_style in segments:
        line.append(text, style=cell_style)
    line.rstrip()
    console.print(line, soft_wrap=True)


def _cmd_add(args: argparse.Namespace, path: Path) -> int:
    expense = Expense(
        date=storage.parse_date(args.date) if args.date else date.today(),
        amount=storage.parse_amount(args.amount),
        category=args.category.strip() or "other",
        note=args.note,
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
    amount_column = headers.index("AMOUNT")

    def cells(row: Sequence[str]) -> list[str]:
        aligned = []
        for i, (cell, width) in enumerate(zip(row, widths)):
            if i == len(headers) - 1:
                aligned.append(cell)
            elif i == 0:
                aligned.append(f"{cell:>{width}}")
            else:
                aligned.append(f"{cell:<{width}}")
        return aligned

    # Colour only for a real terminal (and not TERM=dumb); everything else gets
    # the plain text, unchanged from before.
    console = Console(highlight=False)
    styled = console.is_terminal and console.color_system is not None

    _print_segments(console, _row_segments(cells(headers)), styled=styled, style=HEADER_STYLE)
    for (_, expense), row in zip(selected, rows):
        red_at = amount_column if expense.amount > AMOUNT_RED_ABOVE else None
        _print_segments(console, _row_segments(cells(row), red_at=red_at), styled=styled)

    total = sum((expense.amount for _, expense in selected), Decimal("0.00"))
    summary = [
        (f"{len(selected)} expense(s), total ", None),
        (f"{total:.2f}", AMOUNT_STYLE if total > AMOUNT_RED_ABOVE else None),
    ]
    _print_segments(console, summary, styled=styled)
    return 0


def _cmd_export(args: argparse.Namespace, path: Path) -> int:
    month = storage.parse_month(args.month) if args.month else None
    destination = Path(args.destination).expanduser()
    count = storage.export_expenses(path, destination, month=month)
    scope = f" for {month}" if month else ""
    print(f"Exported {count} expense(s){scope} to {destination}")
    return 0


def _cmd_chart(args: argparse.Namespace, path: Path) -> int:
    destination = Path(args.destination).expanduser()
    months = chart.save_monthly_chart(path, destination)
    print(f"Saved chart of {months} month(s) to {destination}")
    return 0


def _cmd_import(args: argparse.Namespace, path: Path) -> int:
    result = storage.import_expenses(
        path,
        Path(args.source).expanduser(),
        date_column=args.date_column,
        amount_column=args.amount_column,
        description_column=args.description_column,
        category_column=args.category_column,
        date_format=args.date_format,
    )

    summary = f"Imported {len(result.imported)} expense(s)"
    details = []
    if result.duplicates:
        details.append(f"skipped {result.duplicates} duplicate(s)")
    if result.ignored:
        details.append(f"ignored {result.ignored} row(s) with no positive amount")
    if details:
        summary = f"{summary}, {', '.join(details)}"
    print(summary)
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
    "chart": _cmd_chart,
    "export": _cmd_export,
    "import": _cmd_import,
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
