import sqlite3
from pathlib import Path

import pytest

from orm_mcp_bench.generate import app_key, generate
from orm_mcp_bench.questions import QUESTIONS, gold


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("data") / "shop.sqlite"
    generate(path, app_key())
    connection = sqlite3.connect(path)
    yield connection
    connection.close()


def test_question_ids_are_unique():
    assert len({question.id for question in QUESTIONS}) == len(QUESTIONS)


@pytest.mark.parametrize("question", [q for q in QUESTIONS if q.kind != "refuse"], ids=lambda q: q.id)
def test_every_answerable_question_has_a_gold_answer(db, question):
    assert gold(db, question) not in (None, [], "")


@pytest.mark.parametrize("question", [q for q in QUESTIONS if q.unique_top], ids=lambda q: q.id)
def test_top_answers_have_no_tie(db, question):
    sql = question.gold_sql.replace("SELECT ", "SELECT ", 1)
    order = sql.split("ORDER BY ")[1].split(" DESC")[0]
    ranked = db.execute(sql.replace(f"ORDER BY {order} DESC", f"ORDER BY {order} DESC LIMIT 2").replace("SELECT ", f"SELECT {order}, ", 1)).fetchall()
    assert len(ranked) == 2 and ranked[0][0] != ranked[1][0]


def test_the_rules_change_the_answer(db):
    naive = db.execute("SELECT SUM(total) FROM orders WHERE status = 'paid'").fetchone()[0]
    assert round(naive, 3) != gold(db, QUESTIONS[0])


def test_generation_is_deterministic(tmp_path):
    generate(tmp_path / "a.sqlite", app_key())
    generate(tmp_path / "b.sqlite", app_key())
    assert (tmp_path / "a.sqlite").read_bytes() == (tmp_path / "b.sqlite").read_bytes()
