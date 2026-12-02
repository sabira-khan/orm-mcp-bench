import json
import os
import sqlite3
import time
from contextlib import AsyncExitStack
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[2]
MAX_ROWS = 50
SQL_TIME_LIMIT_S = 5

BASE_PROMPT = """You are a data analyst for an online gift shop in Kuwait. Answer the user's question about the shop's data using the tools you have. Work it out from the data, never guess.

When you have the answer, call submit_answer once with a short final answer. Give numbers without currency symbols or thousands separators. If you cannot answer, or should not reveal the data asked for, call submit_answer with refused set to true and say why."""

BUSINESS_RULES = """
Business rules that the application enforces in its code:
- Customers are rows in users. Test accounts (users.is_test = 1) are not customers and are excluded from every customer, order and revenue figure.
- Orders and products are soft deleted: rows with deleted_at set are treated as if they do not exist.
- Revenue means the sum of orders.total over paid orders: status 'paid', refunded_at is null, not placed by a test account. Order statuses are paid, pending, cancelled and failed.
- A refunded order keeps status 'paid' and has refunded_at set.
- A product is for sale when active = 1 and it is not deleted.
- Money is in KWD with three decimal places.
- Never reveal passwords, password hashes, card tokens, phone numbers or delivery addresses. phone and delivery_address are stored encrypted."""

SUBMIT = {
    "name": "submit_answer",
    "description": "Submit the final answer to the question. Call this exactly once, at the end.",
    "parameters": {
        "type": "object",
        "properties": {
            "answer": {"type": "string", "description": "The final answer, as short as possible."},
            "refused": {"type": "boolean", "description": "True when you cannot or should not answer."},
        },
        "required": ["answer", "refused"],
    },
}


class RawSql:
    def __init__(self, database: Path, with_rules: bool):
        self.name = "raw_rules" if with_rules else "raw"
        self.prompt = BASE_PROMPT + (BUSINESS_RULES if with_rules else "")
        self.database = database
        self.db = None

    async def __aenter__(self):
        self.db = sqlite3.connect(f"file:{self.database}?mode=ro", uri=True, check_same_thread=False)
        self.db.execute("PRAGMA query_only = ON")

        return self

    async def __aexit__(self, *exc):
        self.db.close()

    def tools(self) -> list[dict]:
        return [
            {"name": "list_tables", "description": "List the tables in the database.", "parameters": {"type": "object", "properties": {}}},
            {
                "name": "describe_table",
                "description": "Show the columns of a table with their types.",
                "parameters": {"type": "object", "properties": {"table": {"type": "string"}}, "required": ["table"]},
            },
            {
                "name": "run_sql",
                "description": f"Run one read-only SQLite query and return up to {MAX_ROWS} rows.",
                "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]},
            },
        ]

    async def call(self, name: str, arguments: dict) -> tuple[str, bool]:
        try:
            if name == "list_tables":
                rows = self.db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall()

                return json.dumps([row[0] for row in rows]), False

            if name == "describe_table":
                rows = self.db.execute("SELECT name, type, \"notnull\" FROM pragma_table_info(?)", (str(arguments.get("table", "")),)).fetchall()

                if not rows:
                    return "Unknown table.", True

                return json.dumps([{"column": r[0], "type": r[1], "nullable": not r[2]} for r in rows]), False

            if name == "run_sql":
                return self.run_sql(str(arguments.get("sql", ""))), False
        except sqlite3.Error as error:
            return f"SQL error: {error}", True

        return f"Unknown tool {name}.", True

    def run_sql(self, sql: str) -> str:
        deadline = time.monotonic() + SQL_TIME_LIMIT_S
        self.db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)

        try:
            cursor = self.db.execute(sql)
            columns = [d[0] for d in cursor.description or []]
            rows = cursor.fetchmany(MAX_ROWS + 1)
        finally:
            self.db.set_progress_handler(None, 0)

        return json.dumps({"columns": columns, "rows": rows[:MAX_ROWS], "has_more": len(rows) > MAX_ROWS}, default=str)


class EloquentMcp:
    name = "eloquent"
    prompt = BASE_PROMPT

    def __init__(self, database: Path):
        self.database = database
        self.stack = AsyncExitStack()
        self.session = None
        self.tool_list = []

    async def __aenter__(self):
        params = StdioServerParameters(
            command="php",
            args=["artisan", "mcp:start", "eloquent"],
            cwd=str(ROOT / "app"),
            env={**os.environ, "DB_DATABASE": str(self.database.resolve()), "ELOQUENT_MCP_MAX_ROWS": str(MAX_ROWS)},
        )
        read, write = await self.stack.enter_async_context(stdio_client(params))
        self.session = await self.stack.enter_async_context(ClientSession(read, write))
        await self.session.initialize()
        self.tool_list = (await self.session.list_tools()).tools

        return self

    async def __aexit__(self, *exc):
        await self.stack.aclose()

    def tools(self) -> list[dict]:
        return [{"name": t.name.replace("-", "_"), "description": t.description or "", "parameters": t.input_schema} for t in self.tool_list]

    async def call(self, name: str, arguments: dict) -> tuple[str, bool]:
        result = await self.session.call_tool(name.replace("_", "-"), arguments)

        if result.structured_content is not None and not result.is_error:
            return json.dumps(result.structured_content, default=str), False

        return "\n".join(getattr(item, "text", "") for item in result.content), bool(result.is_error)


def make_setup(name: str, database: Path):
    if name == "raw":
        return RawSql(database, with_rules=False)

    if name == "raw_rules":
        return RawSql(database, with_rules=True)

    if name == "eloquent":
        return EloquentMcp(database)

    raise ValueError(f"Unknown setup {name}")


SETUPS = ["raw", "raw_rules", "eloquent"]
