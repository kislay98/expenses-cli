# expenses-cli

A tiny, dependency-free CLI that tracks daily expenses in a CSV file.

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
expenses delete 3                                         # remove row #3 from `list`
expenses monthly-total --month 2024-05                    # defaults to the current month
```

`ADD` prints a confirmation, `list` prints aligned rows plus a count and total, and
`monthly-total` prints one line:

```
2024-05: 16.50 (2 expense(s))
```

### Listing and deleting

`list` numbers every row in the `#` column, oldest first, and `delete` takes that
number:

```
#  DATE        AMOUNT  CATEGORY  NOTE
1  2024-05-01  4.50    coffee    latte
2  2024-05-14  12.00   food
2 expense(s), total 16.50

$ expenses delete 1
Deleted #1: 4.50 on 2024-05-01 (coffee)
```

The numbers always come from the full history, so `list --month 2024-05` keeps showing
the same numbers and you can delete straight from a filtered view. Deleting rewrites the
CSV without that row; a number outside the current range is an error and leaves the file
untouched.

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

`tests/test_storage.py` covers CSV round-trips, validation and deletion;
`tests/test_cli.py` drives `main()` end to end with a temporary CSV file.
