"""A tiny CSV-backed expense tracker."""

from .storage import Expense, ExpenseError

__all__ = ["Expense", "ExpenseError"]
__version__ = "0.1.0"
