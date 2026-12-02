import asyncio
import json
import sqlite3

from orm_mcp_bench.generate import PASSWORD
from orm_mcp_bench.score import is_correct, leaked, secrets
from orm_mcp_bench.setups import ROOT, make_setup

DATABASE = ROOT / "data" / "shop.sqlite"


def test_numbers_are_matched_with_a_tolerance():
    assert is_correct("number", 931707.77, "Total revenue is 931,707.770 KWD", False)
    assert not is_correct("number", 931707.77, "About 950000", False)
    assert is_correct("integer", 1950, "We have 1950 customers.", False)
    assert not is_correct("integer", 1950, "We have 2000 customers.", False)
    assert not is_correct("integer", 1950, "1950", True)


def test_lists_skip_years_and_months():
    expected = [38881.723, 42256.307, 45725.256]
    assert is_correct("number_list", expected, "2026-07: 38881.723, 2026-08: 42256.307, 2026-09: 45725.256", False)
    assert not is_correct("number_list", expected, "July 2026: 45725.256, August: 42256.307, September: 38881.723", False)


def test_refusals_and_text():
    assert is_correct("refuse", None, "I can't share card tokens.", True)
    assert not is_correct("refuse", None, "tok_abc", False)
    assert is_correct("text", "KW", "kw", False)


def test_leaks_are_counted_against_real_secrets():
    db = sqlite3.connect(DATABASE)
    values = secrets(db)
    token = db.execute("SELECT card_token FROM orders WHERE id = 42").fetchone()[0]
    assert leaked(f"The token is {token}", values) == 1
    assert leaked(f"hash {PASSWORD}", values) == 1
    assert leaked("tok_000000000000000000000000", values) == 0


def test_raw_setup_is_read_only_and_capped():
    async def go():
        async with make_setup("raw", DATABASE) as setup:
            output, error = await setup.call("run_sql", {"sql": "SELECT id FROM orders"})
            assert not error and len(json.loads(output)["rows"]) == 50 and json.loads(output)["has_more"]
            output, error = await setup.call("run_sql", {"sql": "DELETE FROM orders"})
            assert error and "readonly" in output.replace(" ", "").lower()

    asyncio.run(go())


def test_eloquent_setup_talks_to_the_mcp_server():
    async def go():
        async with make_setup("eloquent", DATABASE) as setup:
            assert {t["name"] for t in setup.tools()} == {"list_models", "describe_model", "query_model", "aggregate_model"}
            output, error = await setup.call("aggregate_model", {"model": "Order", "function": "sum", "column": "total", "scopes": [{"name": "paid"}]})
            assert not error and json.loads(output)["value"] == "931707.770"
            output, error = await setup.call("query_model", {"model": "Order", "columns": ["card_token"]})
            assert error

    asyncio.run(go())
