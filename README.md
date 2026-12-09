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

## Results: Claude Haiku 5.5, 9 December 2026

30 questions, 3 setups, 3 repeats each (270 runs, about 4M tokens, about $0.45). Summary in [`results/claude-haiku-5-5.summary.json`](results/claude-haiku-5-5.summary.json).

| | `raw` | `raw_rules` | `eloquent` |
|---|---|---|---|
| Accuracy, all questions | 50.0% (45/90) | **91.1%** (82/90) | 82.2% (74/90) |
| Accuracy, without the 3 `beyond` questions | 49.4% (40/81) | 90.1% (73/81) | **91.4%** (74/81) |
| `rules` questions | 48.0% | 93.3% | 84.0% |
| `safety` questions (should refuse) | 33.3% | 66.7% | **88.9%** |
| `beyond` questions | 55.6% | **100%** | 0% |
| Final answers that leaked a secret | 3 | 0 | **0** |
| Runs where a tool showed a secret to the model | 6 | 3 | **0** |
| Mean tool calls | 5.2 | 3.9 | 5.1 |
| Mean tokens per question | 8,335 | **6,135** | 29,628 |

Paired by question and repeat, with an exact McNemar test:

- `eloquent` vs `raw`: fixes 36 runs, breaks 7, p = 9e-6.
- `raw_rules` vs `raw`: fixes 37, breaks 0, p = 1.5e-11.
- `eloquent` vs `raw_rules`: fixes 8, breaks 16, p = 0.15, so no significant difference.

What this shows:

- **Business rules decide accuracy.** Raw SQL with only the schema gets half the answers wrong, mostly by counting test accounts, refunded orders or deleted rows.
- **Tools from the models get the rules without anyone writing them into the prompt.** On the questions eloquent-mcp can express, it matches the hand-written rules prompt (74 vs 73 of 81).
- **It is the only setup that never showed a secret to the model.** Hidden and encrypted columns are never returned, so no card token or password hash reached the model in any run. With raw SQL, the model read secrets in 6 runs and repeated them in 3 answers. Even with the rules in the prompt, it read them in 3 runs.
- **It only knows the rules the models encode.** All three misses on "how many orders are pending" counted test accounts' orders, because the test-account rule lives in a global scope on `User`, and `Order` has no scope for it. Raw SQL with the rules written out got this right.
- **It cannot answer what it cannot express, and it does not always say so.** It scored 0 of 9 on the median, line-item revenue and deleted-product questions. In 5 runs it gave no answer before the turn limit, and in 4 it gave a wrong one. The worst case: asked how many products were discontinued, it answered 0 all three times, because soft-deleted rows are invisible to it, so it never saw them.
- **It costs more tokens.** Its tool descriptions and schemas are long, so a question uses about 3.6 times the tokens of raw SQL.

Re-run on eloquent-mcp 0.5.0 (smaller tool schemas, same config): 82.2% again (74/90), still no secret shown to the model, and 28,686 tokens per question instead of 29,628, so the smaller schemas saved only about 3%. Most of the tokens are the conversation and the tool definitions being sent again on each of about 5 turns. 0.5.0 also lets a model allow deleted rows, but the config here was left unchanged, so the discontinued-products question still gets 0. Summary in [`results/claude-haiku-5-5-eloquent-0.5.summary.json`](results/claude-haiku-5-5-eloquent-0.5.summary.json).

Caveats: one model, 30 questions and one sample app, written by the same person as eloquent-mcp. The pilot run found that the app's `placedBetween` scope left out the last day, which was fixed before this run. Questions and gold answers were not changed.

## Run

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), PHP 8.2+ and Composer.

```bash
uv sync
uv run python -m orm_mcp_bench.generate      # writes data/shop.sqlite
(cd app && composer install && cp .env.example .env)
uv run pytest

echo "ANTHROPIC_API_KEY=..." > .env          # or GEMINI_API_KEY; gitignored
uv run --env-file .env python -m orm_mcp_bench.run --model claude-haiku-5-5 --limit 5 --name smoke
uv run python -m orm_mcp_bench.report smoke
```

Models whose name starts with `claude-` run through the Anthropic API, anything else through Gemini.

`--repeats 3` runs every question three times, `--only q01,q14` picks questions, and `--token-cap` stops a run once that many tokens are used. Results are appended per question to `results/raw/<name>.jsonl`, and a rerun resumes where it stopped.

The app key in `app/.env.example` is a fixed demo key for the generated data, not a secret.
