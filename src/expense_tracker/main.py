
from fastmcp import FastMCP

import asyncio
import json
import logging
import math
import sqlite3

from datetime import datetime
from pathlib import Path

import aiosqlite


# --------------------------------------------------
# 1. CONFIGURATION
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[2]

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "expenses.db"
CATEGORIES_PATH = BASE_DIR / "categories.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger(__name__)

mcp = FastMCP("ExpenseTracker")


# --------------------------------------------------
# 2. DATABASE INITIALIZATION
# --------------------------------------------------

def init_db():
    """Create the expenses table if it does not exist."""

    try:
        with sqlite3.connect(DB_PATH) as conn:

            conn.execute("PRAGMA journal_mode=WAL")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    amount REAL NOT NULL CHECK(amount > 0),
                    category TEXT NOT NULL,
                    subcategory TEXT DEFAULT '',
                    note TEXT DEFAULT ''
                )
            """)

        logger.info("Database initialized successfully.")

    except sqlite3.Error:
        logger.exception("Database initialization failed.")
        raise


# Initialize database when the server starts.
init_db()


# --------------------------------------------------
# 3. VALIDATION HELPERS
# --------------------------------------------------

def validate_date(date: str):
    """Validate date format: YYYY-MM-DD."""

    try:
        parsed_date = datetime.strptime(date, "%Y-%m-%d")

        if parsed_date.strftime("%Y-%m-%d") != date:
            raise ValueError

    except (ValueError, TypeError):
        raise ValueError(
            "Invalid date. Use YYYY-MM-DD format."
        )


def validate_amount(amount: float):
    """Validate expense amount."""

    if isinstance(amount, bool):
        raise ValueError("Amount must be a valid number.")

    try:
        amount = float(amount)
    except (ValueError, TypeError):
        raise ValueError("Amount must be a valid number.")

    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("Amount must be greater than zero.")

    return amount


def validate_category(category: str):
    """Validate expense category."""

    if not isinstance(category, str) or not category.strip():
        raise ValueError("Category cannot be empty.")

    return category.strip()


def validate_date_range(start_date: str, end_date: str):
    """Validate date range."""

    validate_date(start_date)
    validate_date(end_date)

    if start_date > end_date:
        raise ValueError(
            "Start date cannot be later than end date."
        )


# --------------------------------------------------
# 4. ADD EXPENSE TOOL
# --------------------------------------------------

@mcp.tool()
async def add_expense(
    date: str,
    amount: float,
    category: str,
    subcategory: str = "",
    note: str = ""
):
    """
    Add a new expense entry.

    Args:
        date: Expense date in YYYY-MM-DD format.
        amount: Expense amount, greater than zero.
        category: Expense category.
        subcategory: Optional expense subcategory.
        note: Optional description.
    """

    try:
        validate_date(date)

        amount = validate_amount(amount)

        category = validate_category(category)

        if not isinstance(subcategory, str):
            raise ValueError("Subcategory must be text.")

        if not isinstance(note, str):
            raise ValueError("Note must be text.")

        async with aiosqlite.connect(DB_PATH) as conn:

            cursor = await conn.execute(
                """
                INSERT INTO expenses
                (date, amount, category, subcategory, note)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    date,
                    amount,
                    category,
                    subcategory.strip(),
                    note.strip()
                )
            )

            expense_id = cursor.lastrowid

            await conn.commit()

            await cursor.close()

        logger.info("Expense added: ID %s", expense_id)

        return {
            "status": "success",
            "id": expense_id,
            "message": "Expense added successfully."
        }

    except ValueError as e:

        return {
            "status": "error",
            "message": str(e)
        }

    except Exception:

        logger.exception("Failed to add expense.")

        return {
            "status": "error",
            "message": "An unexpected database error occurred."
        }


# --------------------------------------------------
# 5. LIST EXPENSES TOOL
# --------------------------------------------------

@mcp.tool()
async def list_expenses(
    start_date: str,
    end_date: str
):
    """
    List expenses within an inclusive date range.

    Args:
        start_date: Starting date in YYYY-MM-DD format.
        end_date: Ending date in YYYY-MM-DD format.
    """

    try:
        validate_date_range(start_date, end_date)

        async with aiosqlite.connect(DB_PATH) as conn:

            conn.row_factory = aiosqlite.Row

            cursor = await conn.execute(
                """
                SELECT
                    id,
                    date,
                    amount,
                    category,
                    subcategory,
                    note
                FROM expenses
                WHERE date BETWEEN ? AND ?
                ORDER BY date DESC, id DESC
                """,
                (start_date, end_date)
            )

            rows = await cursor.fetchall()

            await cursor.close()

            expenses = [dict(row) for row in rows]

        return {
            "status": "success",
            "count": len(expenses),
            "expenses": expenses
        }

    except ValueError as e:

        return {
            "status": "error",
            "message": str(e)
        }

    except Exception:

        logger.exception("Failed to list expenses.")

        return {
            "status": "error",
            "message": "An unexpected database error occurred."
        }


# --------------------------------------------------
# 6. SUMMARIZE EXPENSES TOOL
# --------------------------------------------------

@mcp.tool()
async def summarize(
    start_date: str,
    end_date: str,
    category: str | None = None
):
    """
    Summarize expenses by category.

    Args:
        start_date: Starting date in YYYY-MM-DD format.
        end_date: Ending date in YYYY-MM-DD format.
        category: Optional category filter.
    """

    try:
        validate_date_range(start_date, end_date)

        query = """
            SELECT
                category,
                SUM(amount) AS total_amount,
                COUNT(*) AS count
            FROM expenses
            WHERE date BETWEEN ? AND ?
        """

        params = [start_date, end_date]

        if category is not None:

            category = validate_category(category)

            query += " AND category = ?"

            params.append(category)

        query += """
            GROUP BY category
            ORDER BY total_amount DESC
        """

        async with aiosqlite.connect(DB_PATH) as conn:

            conn.row_factory = aiosqlite.Row

            cursor = await conn.execute(query, params)

            rows = await cursor.fetchall()

            await cursor.close()

            summary = [dict(row) for row in rows]

        grand_total = sum(
            row["total_amount"] for row in summary
        )

        return {
            "status": "success",
            "grand_total": grand_total,
            "categories": summary
        }

    except ValueError as e:

        return {
            "status": "error",
            "message": str(e)
        }

    except Exception:

        logger.exception("Failed to summarize expenses.")

        return {
            "status": "error",
            "message": "An unexpected database error occurred."
        }


# --------------------------------------------------
# 7. CATEGORIES RESOURCE
# --------------------------------------------------

@mcp.resource(
    "expense://categories",
    mime_type="application/json"
)
def categories():
    """
    Return available expense categories.
    """

    default_categories = {
        "categories": [
            "Food & Dining",
            "Transportation",
            "Shopping",
            "Entertainment",
            "Bills & Utilities",
            "Healthcare",
            "Travel",
            "Education",
            "Business",
            "Other"
        ]
    }

    try:

        if CATEGORIES_PATH.exists():

            with open(
                CATEGORIES_PATH,
                "r",
                encoding="utf-8"
            ) as file:

                data = json.load(file)

            return json.dumps(data, indent=2)

        logger.warning(
            "categories.json not found. Using default categories."
        )

        return json.dumps(default_categories, indent=2)

    except (OSError, json.JSONDecodeError):

        logger.exception("Failed to load categories.")

        return json.dumps(
            {
                "error": "Unable to load expense categories."
            }
        )


# --------------------------------------------------
# 8. START MCP SERVER
# --------------------------------------------------

if __name__ == "__main__":

    logger.info("Starting Expense Tracker MCP Server...")

    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=8000
    )
