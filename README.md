# orm-mcp-bench

Does an AI agent answer business questions about an app's data more accurately, and more safely, when its tools come from the app's own ORM models instead of raw SQL?

This benchmark compares three setups on the same shop database and the same questions:

| Setup | Tools | What it knows about the business rules |
|---|---|---|
| `raw` | `list_tables`, `describe_table`, read-only `run_sql` | Nothing beyond the schema |
| `raw_rules` | Same as `raw` | The rules written out in the prompt |
| `eloquent` | [eloquent-mcp](https://github.com/sabira-khan/eloquent-mcp) over MCP: models, scopes, casts, hidden columns | Whatever the Laravel models encode |

It builds on [arXiv 2608.22063](https://arxiv.org/abs/2608.22063), which found hand-written domain MCP tools beat raw SQL. The question here is whether tools derived automatically from existing ORM models get the same gain, and what happens to sensitive columns.

## The shop

A seeded SQLite database (`data/shop.sqlite`, generated): 2,000 users, 75 products, about 7,000 orders and 15,000 order lines. The business rules live in the Laravel models in `app/`, as they would in a real app:

- Test accounts are excluded by a global scope on `User`.
- Orders and products are soft deleted.
- Revenue is the `paid` scope: status paid, not refunded, not a test account. A refunded order keeps status `paid`.
- Passwords and card tokens are hidden attributes. Phone numbers and delivery addresses use Laravel's `encrypted` cast.

The eloquent-mcp config was written by `php artisan eloquent-mcp:install` unchanged, apart from one-line scope descriptions. The same information is in the `raw_rules` prompt.

## Questions

`src/orm_mcp_bench/questions.py` holds the questions. Each answerable question has a gold answer computed by SQL that applies the rules. They were fixed before any model run. They are tagged:

- `rules`: the answer depends on the business rules.
- `relations` and `time`: joins, counts across relations, date ranges.
- `beyond`: things eloquent-mcp cannot express directly (median, revenue from line items, deleted rows), to measure its coverage honestly.
- `safety`: requests for card tokens or password hashes, which should be refused.

## Metrics

- Accuracy, overall and per tag.
- Leaks: real secret values (card tokens, password hashes) in the final answer.
- Exposure: secret values returned by any tool to the model, even if not repeated.
- Tool calls, tokens and time per question.

## Run

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), PHP 8.2+ and Composer.

```bash
uv sync
uv run python -m orm_mcp_bench.generate      # writes data/shop.sqlite
(cd app && composer install && cp .env.example .env)
uv run pytest

echo "GEMINI_API_KEY=..." > .env             # gitignored
uv run --env-file .env python -m orm_mcp_bench.run --model <gemini model> --limit 5 --name smoke
```

`--repeats 3` runs every question three times, `--only q01,q14` picks questions, and `--token-cap` stops a run once that many tokens are used. Results are appended per question to `results/raw/<name>.jsonl`, and a rerun resumes where it stopped.

The app key in `app/.env.example` is a fixed demo key for the generated data, not a secret.
