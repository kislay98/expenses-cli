# expenses-cli

A tiny CLI that tracks daily expenses in a CSV file. Runtime dependencies are
[rich](https://github.com/Textualize/rich), used for coloured `list` output,
[openpyxl](https://openpyxl.readthedocs.io/), used by `export`, and
[matplotlib](https://matplotlib.org/), used by `chart`.

## Install

```sh
pip install -e .          # gives you the `expenses` command
# or, without installing:
python -m expenses --help
```

## Usage

```sh
expenses add 4.50 --category coffee --note "flat white"   # defaults to today
expenses add 12 --date 2024-05-14 --category food
expenses list                                             # all expenses, oldest first
expenses list --month 2024-05
expenses edit 3 --amount 5.25                             # change row #3 from `list`
expenses edit 3 --category food                           # ...or only its category
expenses delete 3                                         # remove row #3 from `list`
expenses import statement.csv                             # import a bank statement
expenses export report.xlsx                               # write an Excel workbook
expenses export may.xlsx --month 2024-05                  # ...for one month
expenses chart chart.png                                  # bar chart of monthly totals
expenses chart                                            # ...defaults to chart.png
expenses monthly-total --month 2024-05                    # defaults to the current month
```

`ADD` prints a confirmation, `list` prints aligned rows plus a count and total, and
`monthly-total` prints one line:

```
2024-05: 16.50 (2 expense(s))
```

### Listing, editing and deleting

`list` numbers every row in the `#` column, oldest first, and `edit`/`delete` take that
number:

```
#  DATE        AMOUNT  CATEGORY  NOTE
1  2024-05-01  4.50    coffee    latte
2  2024-05-14  12.00   food
2 expense(s), total 16.50

$ expenses edit 2 --amount 15.25 --category dining
Edited #2: 12.00 -> 15.25, food -> dining (2024-05-14)

$ expenses delete 1
Deleted #1: 4.50 on 2024-05-01 (coffee)
```

The numbers always come from the full history, so `list --month 2024-05` keeps showing
the same numbers and you can edit or delete straight from a filtered view. Both commands
rewrite the CSV; a number outside the current range is an error and leaves the file
untouched.

### Importing bank statements

`import` reads a bank statement CSV and appends its rows to your expense file:

```sh
expenses import statement.csv
# Imported 2 expense(s), skipped 1 duplicate(s)
```

It recognises common statement column names without configuration — for example
`Txn Date`/`Transaction Date`, `Debit`/`Amount`/`Withdrawal`, and
`Description`/`Memo`/`Narrative` — and maps them to our `date`, `amount` and `note`
fields. Categories are taken from a `Category` column when present, otherwise the row
gets `other`. Use the column flags when your bank uses different headings, and
`--date-format` for non-ISO dates:

```sh
expenses import statement.csv \
  --date-column "When" --amount-column "Value" \
  --description-column "What" --category-column "Kind" \
  --date-format "%m/%d/%Y"
```

Amounts may include currency symbols, thousands commas or accounting parentheses.
Blank, zero and negative amounts (credits or card payments) are ignored and counted in
the summary.

Duplicates are skipped: a row counts as a duplicate when its date, amount and
description match an existing expense or an earlier row in the same statement.
Category is deliberately ignored, so importing the same statement again after
re-categorising rows still imports nothing. Parsing is all-or-nothing — if any expense
row has a bad date or amount, the command reports the file and row number and leaves
the expense file unchanged.

### Exporting to Excel

`export` writes the expenses to an `.xlsx` workbook using
[openpyxl](https://openpyxl.readthedocs.io/):

```sh
expenses export report.xlsx
# Exported 12 expense(s) to report.xlsx

expenses export may.xlsx --month 2024-05
# Exported 2 expense(s) for 2024-05 to may.xlsx
```

The workbook has one sheet named `Expenses` with `Date`, `Amount`, `Category` and
`Note` columns, ordered oldest first. Dates are real Excel dates formatted as
`yyyy-mm-dd`, amounts are numbers formatted with two decimals, and notes are kept
verbatim. The header is bold, the header row stays visible while scrolling, and an
autofilter is added when there are rows. `--month` limits the export to one `YYYY-MM`
without changing the CSV. Exporting an empty history still creates the workbook with
just the header row, and the destination's parent directories are created if needed.

### Charting monthly totals

`chart` saves a bar chart of each month's total as a PNG using
[matplotlib](https://matplotlib.org/):

```sh
expenses chart chart.png
# Saved chart of 12 month(s) to chart.png

expenses chart
# Saved chart of 12 month(s) to chart.png
```

Months appear oldest first and only months with expenses get a bar. Each bar is
labelled with its total, and the chart is rendered with the non-interactive Agg
backend, so it works over SSH or without a display. The destination is optional
and defaults to `chart.png`. Parent directories are created as needed and an
existing file is overwritten atomically. An empty
history is an error rather than an empty chart, and the CSV is never changed.
The output is always PNG regardless of the destination's extension.

### Colour

On a terminal, `list` highlights the header and shows any amount over 100 — and the
total, when it is over 100 too — in red:

```
#  DATE        AMOUNT  CATEGORY  NOTE
1  2024-05-01  4.50    coffee    latte
2  2024-05-14  150.00  travel    flight
2 expense(s), total 154.50
```

The rule is "over 100", so 100.00 stays plain and 100.01 is red. Output is only coloured
for a terminal: redirecting or piping it (`expenses list > report.txt`,
`expenses list | grep travel`) writes exactly the same plain text as before, with no
escape codes to strip. `NO_COLOR` turns the colours off and `FORCE_COLOR` turns them on
for a redirected stream, per the usual conventions.

`edit` needs at least one of `--amount`/`--category` and keeps everything you leave out
(the date, the note and the row's position in the file, so numbers don't shift). The
amount is validated like `add`'s and stored with two decimals; an empty category is an
error rather than silently becoming `other`.

### Choosing the file

The CSV path is resolved in this order:

1. `--file PATH` (must come before the command: `expenses --file work.csv list`)
2. the `EXPENSES_FILE` environment variable
3. `expenses.csv` in the current directory

### CSV format

```csv
date,amount,category,note
2024-05-01,4.50,coffee,latte
2024-05-14,12.00,food,
```

Dates are `YYYY-MM-DD`, amounts are positive with two decimals, and money is summed
with `Decimal` so totals don't drift like floats do.

The file is read and written with Python's `csv` module using its default `excel`
dialect, so ordinary comma-separated rows stay readable. A note (or category) that
contains a comma, a double quote or a line break is quoted automatically, and any
double quote inside it is written twice, as the CSV format requires. Notes are stored
verbatim, including leading/trailing spaces and line breaks:

```csv
date,amount,category,note
2024-05-01,4.50,coffee,"latte, extra hot"
2024-05-02,9.00,food,"he said ""thanks"""
2024-05-03,3.00,other,"line one
line two"
```

Files are opened with `newline=""` so the `csv` module does its own newline handling;
this keeps `\n`, `\r\n` and `\r` inside quoted fields intact on every platform.

### Exit codes

| code | meaning                                    |
|------|--------------------------------------------|
| 0    | success                                    |
| 1    | file system error (e.g. unwritable path)   |
| 2    | bad input or malformed CSV                 |

## Tests

```sh
pip install -e ".[dev]"
pytest
```

`tests/test_storage.py` covers CSV round-trips, validation, editing and deletion;
`tests/test_cli.py` drives `main()` end to end with a temporary CSV file, including the
coloured-terminal versus plain-pipe output split; `tests/test_export.py` checks the
Excel workbook's headers, cell types and month filtering; `tests/test_chart.py` checks
the monthly aggregation, the chart's bars and labels, and the saved PNG.
