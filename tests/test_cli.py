"""End-to-end tests driving the CLI's argument parsing and output."""

import pytest

from expenses.cli import main
from expenses.storage import ENV_FILE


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


def test_add_writes_row_and_reports_it(run, csv_file):
    code, out, err = run("add", "4.50", "--date", "2024-05-01", "--category", "coffee", "--note", "latte")

    assert (code, err) == (0, "")
    assert "Added 4.50 on 2024-05-01 (coffee)" in out
    assert csv_file.read_text().splitlines()[1] == "2024-05-01,4.50,coffee,latte"


def test_add_defaults_to_today_and_general_category(run, csv_file):
    from datetime import date

    code, out, _ = run("add", "3")

    assert code == 0
    assert date.today().isoformat() in out
    assert csv_file.read_text().splitlines()[1].endswith(",3.00,general,")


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
    assert lines[0].split() == ["DATE", "AMOUNT", "CATEGORY", "NOTE"]
    assert lines[1].startswith("2024-05-01") and "4.00" in lines[1] and "latte" in lines[1]
    assert lines[2].startswith("2024-05-02")
    assert lines[3] == "2 expense(s), total 6.50"


def test_list_month_filter(run):
    run("add", "1.00", "--date", "2024-05-01")
    run("add", "2.00", "--date", "2024-06-01")

    code, out, _ = run("list", "--month", "2024-06")

    assert code == 0
    assert "2024-06-01" in out
    assert "2024-05-01" not in out
    assert "1 expense(s), total 2.00" in out


def test_list_rejects_bad_month(run):
    code, _, err = run("list", "--month", "2024-13")
    assert code == 2
    assert "invalid month" in err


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
