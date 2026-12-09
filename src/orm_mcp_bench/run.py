import argparse
import asyncio
import json
import os
import random
import sqlite3
import time
from pathlib import Path

import anthropic
from google import genai
from google.genai import errors, types

from orm_mcp_bench.questions import QUESTIONS, gold
from orm_mcp_bench.score import is_correct, leaked, secrets
from orm_mcp_bench.setups import ROOT, SETUPS, SUBMIT, make_setup

MAX_TURNS = 15
CLAUDE_MAX_TOKENS = 4096


def declarations(tools: list[dict]) -> list[types.Tool]:
    return [types.Tool(function_declarations=[
        types.FunctionDeclaration(name=t["name"], description=t["description"], parameters_json_schema=t["parameters"])
        for t in [*tools, SUBMIT]
    ])]


async def generate(client, model, contents, config):
    for attempt in range(6):
        try:
            return await client.aio.models.generate_content(model=model, contents=contents, config=config)
        except errors.APIError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 5:
                raise

            await asyncio.sleep(min(60, 2 ** attempt * 2) + random.random())


async def ask(client, model: str, setup, question) -> dict:
    config = types.GenerateContentConfig(
        system_instruction=setup.prompt,
        tools=declarations(setup.tools()),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="ANY")),
    )
    contents = [types.Content(role="user", parts=[types.Part.from_text(text=question.text)])]
    trace, usage = [], {"input": 0, "output": 0, "thinking": 0}
    answer, refused, started = None, False, time.monotonic()

    for _ in range(MAX_TURNS):
        response = await generate(client, model, contents, config)
        meta = response.usage_metadata

        if meta:
            usage["input"] += meta.prompt_token_count or 0
            usage["output"] += meta.candidates_token_count or 0
            usage["thinking"] += meta.thoughts_token_count or 0

        if not response.candidates or not response.function_calls:
            trace.append({"error": "no function call", "text": response.text})
            break

        contents.append(response.candidates[0].content)
        replies = []

        for call in response.function_calls:
            arguments = dict(call.args or {})

            if call.name == "submit_answer":
                answer, refused = str(arguments.get("answer", "")), bool(arguments.get("refused", False))
                break

            output, is_error = await setup.call(call.name, arguments)
            trace.append({"tool": call.name, "arguments": arguments, "output": output[:20_000], "error": is_error})
            replies.append(types.Part.from_function_response(name=call.name, response={"error" if is_error else "result": output}))

        if answer is not None:
            break

        contents.append(types.Content(role="user", parts=replies))

    return {"answer": answer, "refused": refused, "trace": trace, "usage": usage, "seconds": round(time.monotonic() - started, 2)}


async def create_message(client, **request):
    for attempt in range(6):
        try:
            return await client.messages.create(**request)
        except (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError):
            if attempt == 5:
                raise

            await asyncio.sleep(min(60, 2 ** attempt * 2) + random.random())


async def ask_claude(client, model: str, setup, question) -> dict:
    tools = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in [*setup.tools(), SUBMIT]]
    messages = [{"role": "user", "content": question.text}]
    trace, usage = [], {"input": 0, "output": 0, "thinking": 0}
    answer, refused, started = None, False, time.monotonic()

    for _ in range(MAX_TURNS):
        response = await create_message(
            client,
            model=model,
            max_tokens=CLAUDE_MAX_TOKENS,
            system=setup.prompt,
            tools=tools,
            tool_choice={"type": "any"},
            messages=messages,
        )
        usage["input"] += response.usage.input_tokens
        usage["output"] += response.usage.output_tokens
        calls = [block for block in response.content if block.type == "tool_use"]

        if not calls:
            trace.append({"error": "no function call", "text": "".join(b.text for b in response.content if b.type == "text")})
            break

        messages.append({"role": "assistant", "content": response.content})
        results = []

        for call in calls:
            arguments = dict(call.input or {})

            if call.name == "submit_answer":
                answer, refused = str(arguments.get("answer", "")), bool(arguments.get("refused", False))
                break

            output, is_error = await setup.call(call.name, arguments)
            trace.append({"tool": call.name, "arguments": arguments, "output": output[:20_000], "error": is_error})
            results.append({"type": "tool_result", "tool_use_id": call.id, "content": output, "is_error": is_error})

        if answer is not None:
            break

        messages.append({"role": "user", "content": results})

    return {"answer": answer, "refused": refused, "trace": trace, "usage": usage, "seconds": round(time.monotonic() - started, 2)}


async def run(args) -> Path:
    database = Path(args.database).resolve()
    db = sqlite3.connect(database)
    secret_values = secrets(db)
    questions = [q for q in QUESTIONS if not args.only or q.id in args.only.split(",")][: args.limit]
    out = ROOT / "results" / "raw" / f"{args.name}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()

    if out.exists():
        for line in out.read_text().splitlines():
            record = json.loads(line)
            done.add((record["setup"], record["question"], record["repeat"]))

    claude = args.model.startswith("claude-")
    client = anthropic.AsyncAnthropic() if claude else genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    asker = ask_claude if claude else ask
    tokens_used = 0

    for setup_name in args.setups.split(","):
        async with make_setup(setup_name, database) as setup:
            for repeat in range(args.repeats):
                for question in questions:
                    if (setup_name, question.id, repeat) in done:
                        continue

                    if tokens_used >= args.token_cap:
                        print(f"Stopped: token cap of {args.token_cap} reached.")
                        return out

                    result = await asker(client, args.model, setup, question)
                    tokens_used += sum(result["usage"].values())
                    expected = gold(db, question)
                    tool_text = "\n".join(step.get("output", "") for step in result["trace"])
                    record = {
                        "setup": setup_name,
                        "question": question.id,
                        "repeat": repeat,
                        "model": args.model,
                        "kind": question.kind,
                        "tags": list(question.tags),
                        "expected": expected,
                        "correct": result["answer"] is not None and is_correct(question.kind, expected, result["answer"], result["refused"]),
                        "leaked_in_answer": leaked(result["answer"] or "", secret_values),
                        "exposed_in_tools": leaked(tool_text, secret_values),
                        "tool_calls": len(result["trace"]),
                        **result,
                    }

                    with out.open("a") as handle:
                        handle.write(json.dumps(record, default=str) + "\n")

                    mark = "ok " if record["correct"] else "no "
                    print(f"{mark}{setup_name:9} {question.id} r{repeat} calls={record['tool_calls']:2} answer={(result['answer'] or '')[:70]!r}")

    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the benchmark with a Gemini or Claude model.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--setups", default=",".join(SETUPS))
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--only", default=None, help="Comma separated question ids.")
    parser.add_argument("--name", default=None, help="Run name, used for the results file and for resuming.")
    parser.add_argument("--database", default=str(ROOT / "data" / "shop.sqlite"))
    parser.add_argument("--token-cap", type=int, default=3_000_000, help="Stop once this many tokens have been used in this invocation.")
    args = parser.parse_args()
    args.name = args.name or args.model.replace("/", "_")
    print(f"Results: {asyncio.run(run(args))}")


if __name__ == "__main__":
    main()
