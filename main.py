#!/usr/bin/env python3
"""
Smart Debugging Agent — Entry point

On startup:
  1. Validates the system prompt against 9 consistency criteria
  2. Displays the conformance report
  3. Enters an interactive debug loop (supports multi-turn conversation)
"""

import asyncio
import sys

from prompt import SYSTEM_PROMPT
from validator import validate_prompt, print_conformance_report
from models import ErrorInput
from agent import run_debug_agent, print_debug_result

CYAN  = "\033[96m"
BOLD  = "\033[1m"
RESET = "\033[0m"
GREEN = "\033[92m"
YELLOW = "\033[93m"


def _banner() -> None:
    print(f"""
{BOLD}{CYAN}
╔══════════════════════════════════════════════════════════╗
║          SMART DEBUGGING AGENT  —  MCP + Claude          ║
║          Powered by: FastMCP · Pydantic · Anthropic       ║
╚══════════════════════════════════════════════════════════╝
{RESET}""")


def _validate_on_startup() -> bool:
    print(f"{BOLD}[Startup] Validating system prompt against consistency rules...{RESET}")
    report = validate_prompt(SYSTEM_PROMPT)
    print_conformance_report(report)

    if report.score < 9:
        print(f"{YELLOW}⚠  Prompt does not meet 100% conformance. "
              f"Proceeding with {report.score}/9 criteria met.{RESET}\n")
        return False

    print(f"{GREEN}✅ Prompt validated — 100% conformance confirmed. Starting agent...{RESET}\n")
    return True


def _prompt_for_error() -> ErrorInput | None:
    print(f"{BOLD}Paste your error message below. "
          f"Type END on a new line when done, or 'quit' to exit.{RESET}")
    lines = []
    while True:
        try:
            line = input()
        except (EOFError, KeyboardInterrupt):
            return None
        if line.strip().lower() == "quit":
            return None
        if line.strip().upper() == "END":
            break
        lines.append(line)

    error_message = "\n".join(lines).strip()
    if not error_message:
        print("No error message provided.")
        return None

    print(f"\n{BOLD}Language (e.g. Python, JavaScript) — press Enter to skip:{RESET}")
    language = input().strip() or None

    print(f"{BOLD}Framework/Library (e.g. FastAPI, React) — press Enter to skip:{RESET}")
    framework = input().strip() or None

    print(f"{BOLD}Version — press Enter to skip:{RESET}")
    version = input().strip() or None

    print(f"{BOLD}Extra context — press Enter to skip:{RESET}")
    extra = input().strip() or None

    return ErrorInput(
        error_message=error_message,
        language=language,
        framework=framework,
        version=version,
        extra_context=extra,
    )


async def main() -> None:
    _banner()
    _validate_on_startup()

    conversation_history: list[dict] = []
    turn = 1

    print(f"{BOLD}{CYAN}Interactive Debug Session{RESET}")
    print("Commands: type your error → END | 'quit' to exit | 'new' to start fresh\n")

    while True:
        print(f"\n{BOLD}[Turn {turn}]{RESET}")
        error_input = _prompt_for_error()

        if error_input is None:
            print(f"\n{CYAN}Goodbye.{RESET}")
            break

        print(f"\n{BOLD}[Agent] Analysing error...{RESET}")
        try:
            result = await run_debug_agent(
                error_input=error_input,
                conversation_history=conversation_history,
                turn_number=turn,
                verbose=True,
            )
            print_debug_result(result)

        except Exception as exc:
            print(f"\n[ERROR] Agent failed: {exc}")
            import traceback
            traceback.print_exc()
            continue

        print(f"\n{BOLD}Continue with a follow-up? (y / n / new){RESET}")
        choice = input().strip().lower()

        if choice == "n" or choice == "quit":
            print(f"\n{CYAN}Session ended.{RESET}")
            break
        elif choice == "new":
            conversation_history = []
            turn = 1
            print(f"\n{GREEN}Starting fresh session.{RESET}")
        else:
            # Carry conversation forward for multi-turn
            turn += 1
            print(f"\n{GREEN}Continuing — turn {turn}. "
                  f"Add new info if you have it.{RESET}")


if __name__ == "__main__":
    asyncio.run(main())
