"""Send one request to a chat role and show what came back: for checking a model or a setting
(e.g. thinking) before a long benchmark.

    uv run python -m scripts.try_role                 # the `check` role, a fixed small example
    uv run python -m scripts.try_role --role answer   # any chat role
    uv run python -m scripts.try_role -n 3            # three times (sampling varies)

Prints the time, why the model stopped (`stop` = finished, `length` = cut off at max_tokens),
token counts, how long the reasoning was, the reply CMP reads, and for `check` the verdicts.
The example is CMP's own smoke-test material (no teacher's text).
"""

import argparse
import sys
import time

import litellm

from core.answer import CHECK_LABELS, parse_verdicts
from llm.client import reply_text
from llm.config import get_model_config
from llm.prompts import prompt

SOURCE = "[1] (osnove_pcelarstva.pptx, str. 3)\nMatica u sezoni dnevno snese do 2.000 jaja."
QUESTION = "koliko jaja dnevno moze snijeti matica"
ANSWER = "Matica u sezoni dnevno može snijeti do 2.000 jaja [1]."


def messages(role: str) -> list[dict]:
    if role == "check":
        text = prompt("answer_check", "check").format(
            sources=SOURCE, question=QUESTION, answer=ANSWER
        )
        return [{"role": "user", "content": text}]
    system = prompt("answer_system", "answer").format(subject="Osnove pčelarstva")
    user = prompt("answer_user", "answer").format(sources=SOURCE, question=QUESTION)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", default="check")
    ap.add_argument("-n", type=int, default=1)
    args = ap.parse_args()
    cfg = get_model_config()
    rc = cfg.role(args.role)
    print(f"{cfg.version}: {args.role} -> {rc.model}, params {rc.params}")
    for i in range(args.n):
        started = time.time()
        resp = litellm.completion(
            model=rc.model,
            messages=messages(args.role),
            api_base=rc.resolved_api_base(),
            **rc.params,
        )
        seconds = time.time() - started
        choice = resp.choices[0]
        msg = choice.message
        reasoning = getattr(msg, "reasoning_content", None) or getattr(msg, "reasoning", None)
        usage = getattr(resp, "usage", None)
        text = reply_text(msg, thinking=rc.params.get("reasoning_effort") != "none")
        print(f"\n--- try {i + 1}: {seconds:.1f} s, stopped because: {choice.finish_reason}")
        if usage:
            print(f"tokens: prompt {usage.prompt_tokens}, generated {usage.completion_tokens}")
        print(
            f"reasoning field: {len(reasoning or '')} characters; "
            f"<think> inline in content: {'<think>' in (msg.content or '')}"
        )
        if reasoning:
            print("reasoning ends with:", reasoning[-300:].replace("\n", " "))
        print("reply CMP reads:", text[:600] if text else "(empty)")
        if args.role == "check":
            print("verdicts:", parse_verdicts(text, CHECK_LABELS))


if __name__ == "__main__":
    main()
