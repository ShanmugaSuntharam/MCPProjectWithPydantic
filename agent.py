"""
Smart Debugging Agent — Agentic loop using Claude API + MCP tools.

Flow:
  1. Start MCP server subprocess
  2. Discover available tools via MCP
  3. Run the agentic loop (Claude calls tools, gets results, repeats)
  4. Return final DebugResult
"""

import asyncio
import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import anthropic
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from models import ErrorInput, DebugResult, ErrorClassification, Fix, SelfCheck, ErrorType, ReasoningType, Confidence
from prompt import SYSTEM_PROMPT

SERVER_PATH = Path(__file__).parent / "server.py"
MODEL       = "claude-sonnet-4-6"
MAX_TOKENS  = 8096


# ── MCP tool helpers ──────────────────────────────────────────────────────────

def _mcp_tools_to_anthropic(tools: list) -> list[dict]:
    """Convert MCP tool descriptors to Anthropic tool_use format."""
    result = []
    for tool in tools:
        result.append({
            "name":        tool.name,
            "description": tool.description or "",
            "input_schema": tool.inputSchema if hasattr(tool, "inputSchema") else {
                "type": "object", "properties": {}, "required": [],
            },
        })
    return result


async def _call_mcp_tool(session: ClientSession, name: str, arguments: dict) -> str:
    """Execute an MCP tool and return its string result."""
    result = await session.call_tool(name, arguments)
    if result.content:
        parts = []
        for block in result.content:
            if hasattr(block, "text"):
                parts.append(block.text)
        return "\n".join(parts)
    return ""


# ── Agentic loop ──────────────────────────────────────────────────────────────

async def run_debug_agent(
    error_input: ErrorInput,
    conversation_history: list[dict] | None = None,
    turn_number: int = 1,
    verbose: bool = True,
) -> DebugResult:
    """
    Run the full agentic debug loop for a given error.

    Args:
        error_input:          The parsed error information.
        conversation_history: Prior turns for multi-turn support.
        turn_number:          Current turn index.
        verbose:              Print intermediate steps.
    """
    client = anthropic.Anthropic()

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_PATH)],
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools_raw      = (await session.list_tools()).tools
            anthropic_tools = _mcp_tools_to_anthropic(tools_raw)

            # Build user message
            user_content = f"Error message:\n```\n{error_input.error_message}\n```"
            if error_input.language:
                user_content += f"\nLanguage: {error_input.language}"
            if error_input.framework:
                user_content += f"\nFramework: {error_input.framework}"
            if error_input.version:
                user_content += f"\nVersion: {error_input.version}"
            if error_input.extra_context:
                user_content += f"\nExtra context: {error_input.extra_context}"
            if turn_number > 1:
                user_content += f"\n\n[Turn {turn_number} — please re-classify if new info changes the diagnosis.]"

            messages: list[dict] = list(conversation_history or [])
            messages.append({"role": "user", "content": user_content})

            retry_count = 0

            # ── Agentic loop ──────────────────────────────────────────────────
            while True:
                if verbose:
                    print(f"\n[Agent] Sending to Claude (turn {turn_number}, retry {retry_count})...")

                response = client.messages.create(
                    model      = MODEL,
                    max_tokens = MAX_TOKENS,
                    system     = SYSTEM_PROMPT,
                    tools      = anthropic_tools,
                    messages   = messages,
                )

                # Collect text and tool calls from response
                assistant_blocks = []
                tool_calls: list[dict[str, Any]] = []

                for block in response.content:
                    assistant_blocks.append(block)
                    if block.type == "tool_use":
                        tool_calls.append({
                            "id":    block.id,
                            "name":  block.name,
                            "input": block.input,
                        })
                    elif block.type == "text" and verbose:
                        print(f"\n[Claude] {block.text[:500]}{'...' if len(block.text) > 500 else ''}")

                messages.append({"role": "assistant", "content": assistant_blocks})

                # Stop condition: no more tool calls
                if not tool_calls or response.stop_reason == "end_turn":
                    break

                # Execute all tool calls and collect results
                tool_results = []
                for tc in tool_calls:
                    if verbose:
                        print(f"\n[Tool] Calling {tc['name']} with: {json.dumps(tc['input'])[:200]}")

                    result_text = await _call_mcp_tool(session, tc["name"], tc["input"])

                    if verbose:
                        print(f"[Tool] Result preview: {result_text[:300]}...")

                    tool_results.append({
                        "type":        "tool_result",
                        "tool_use_id": tc["id"],
                        "content":     result_text,
                    })

                    # Track retries when agent searches again
                    if tc["name"] in ("search_stackoverflow", "search_github_issues"):
                        retry_count += 1

                messages.append({"role": "user", "content": tool_results})

            # ── Extract final text response ───────────────────────────────────
            final_text = ""
            for block in response.content:
                if hasattr(block, "text"):
                    final_text += block.text

            # ── Parse into DebugResult (best-effort) ─────────────────────────
            debug_result = _parse_response(
                final_text,
                error_input,
                retry_count=retry_count,
                turn_number=turn_number,
                session_id=str(uuid.uuid4()),
                session=session,
            )

            return debug_result


def _parse_response(
    text: str,
    error_input: ErrorInput,
    retry_count: int,
    turn_number: int,
    session_id: str,
    session: ClientSession,
) -> DebugResult:
    """
    Parse Claude's markdown response into a structured DebugResult.
    Falls back gracefully if sections are missing.
    """
    import re

    def _extract(pattern: str, default: str = "") -> str:
        m = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
        return m.group(1).strip() if m else default

    # Classification line: "dependency — some description"
    class_line = _extract(
        r"###\s+Error Classification\s*\n(.+?)(?:\n|Reasoning type)",
        "unknown — could not parse",
    )
    parts = class_line.split("—", 1)
    raw_type = parts[0].strip().lower().replace(" ", "_").replace("/", "_")
    one_line  = parts[1].strip() if len(parts) > 1 else class_line

    # Map raw type to enum
    type_map = {
        "dependency":    ErrorType.dependency,
        "configuration": ErrorType.configuration,
        "logic_code_bug": ErrorType.logic_bug,
        "logic_bug":     ErrorType.logic_bug,
        "environment":   ErrorType.environment,
    }
    error_type = type_map.get(raw_type, ErrorType.unknown)

    # Reasoning type from classification block
    reasoning_raw = _extract(
        r"Reasoning type used:\s*([^\n]+)", "extraction"
    ).strip().lower().split("|")[0].strip()
    reasoning_type = ReasoningType.extraction
    for rt in ReasoningType:
        if rt.value in reasoning_raw:
            reasoning_type = rt
            break

    classification = ErrorClassification(
        error_type=error_type,
        reasoning_type=reasoning_type,
        one_line=one_line,
        classification_reason=_extract(
            r"State your classification and your reason[^\n]*\n(.+?)(?:\n###|\Z)", ""
        ) or "See root cause section.",
    )

    root_cause = _extract(
        r"###\s+Root Cause\s*\n(.+?)(?:\n###|\Z)", "Root cause not parsed."
    )

    # Parse fixes
    fixes_raw = _extract(r"###\s+Fixes[^\n]*\n(.+?)(?:\n###|\Z)", "")
    fixes: list[Fix] = []
    for m in re.finditer(
        r"\d+\.\s+\*\*(.+?)\*\*\s*[—-]\s*(.+?)(?=\n\s*\d+\.|\Z)",
        fixes_raw,
        re.DOTALL,
    ):
        title = m.group(1).strip()
        body  = m.group(2).strip()
        src   = re.search(r"Source:\s*(https?://\S+)", body)
        conf  = re.search(r"Confidence:\s*(High|Medium|Low)", body, re.IGNORECASE)
        rank  = re.search(r"Why this ranks[^:]*:\s*(.+?)(?:\n|$)", body)
        fixes.append(Fix(
            title=title,
            steps=body,
            source_url=src.group(1) if src else "No source found",
            confidence=Confidence(conf.group(1).capitalize()) if conf else Confidence.low,
            rank_reason=rank.group(1).strip() if rank else "",
        ))

    if not fixes:
        fixes = [Fix(
            title="See full response",
            steps=text[:500],
            source_url="",
            confidence=Confidence.low,
            rank_reason="Could not parse structured fixes.",
        )]

    # Self-check
    sc_root  = bool(re.search(r"Fix addresses root cause:\s*Yes", text, re.IGNORECASE))
    sc_src   = bool(re.search(r"Source is recent.+?:\s*Yes", text, re.IGNORECASE))
    sc_assump = re.search(r"Assumptions made:\s*(.+?)(?:\n|$)", text)
    assumptions: list[str] = []
    if sc_assump:
        raw = sc_assump.group(1).strip()
        if raw.lower() not in ("none", ""):
            assumptions = [a.strip() for a in raw.split(",")]

    self_check = SelfCheck(
        fix_addresses_root_cause=sc_root,
        source_recent_and_credible=sc_src,
        assumptions=assumptions,
    )

    what_to_try = _extract(
        r"###\s+What to Try First\s*\n(.+?)(?:\n###|\Z)", "See fixes above."
    )

    return DebugResult(
        classification=classification,
        root_cause=root_cause,
        fixes=fixes,
        self_check=self_check,
        what_to_try_first=what_to_try,
        retry_count=retry_count,
        turn_number=turn_number,
    )


def print_debug_result(result: DebugResult) -> None:
    GREEN  = "\033[92m"
    YELLOW = "\033[93m"
    CYAN   = "\033[96m"
    BOLD   = "\033[1m"
    RESET  = "\033[0m"
    RED    = "\033[91m"

    print(f"\n{BOLD}{CYAN}{'='*60}{RESET}")
    print(f"{BOLD}{CYAN}  DEBUG RESULT  (Turn {result.turn_number}){RESET}")
    print(f"{BOLD}{CYAN}{'='*60}{RESET}\n")

    print(f"{BOLD}Error Classification:{RESET}")
    print(f"  Type : {YELLOW}{result.classification.error_type.value}{RESET}")
    print(f"  What : {result.classification.one_line}")
    print(f"  Reasoning type used: {CYAN}{result.classification.reasoning_type.value}{RESET}\n")

    print(f"{BOLD}Root Cause:{RESET}")
    print(f"  {result.root_cause}\n")

    print(f"{BOLD}Fixes (ranked):{RESET}")
    for i, fix in enumerate(result.fixes, 1):
        conf_color = GREEN if fix.confidence.value == "High" else YELLOW if fix.confidence.value == "Medium" else RED
        print(f"  {i}. {BOLD}{fix.title}{RESET}")
        print(f"     Confidence: {conf_color}{fix.confidence.value}{RESET}")
        print(f"     Source    : {fix.source_url}")
        print(f"     Why #{i}   : {fix.rank_reason}")
        print()

    print(f"{BOLD}Self-Check:{RESET}")
    sc = result.self_check
    print(f"  Fix addresses root cause   : {'✅' if sc.fix_addresses_root_cause else '❌'}")
    print(f"  Source recent and credible : {'✅' if sc.source_recent_and_credible else '❌'}")
    print(f"  Assumptions                : {', '.join(sc.assumptions) if sc.assumptions else 'None'}\n")

    print(f"{BOLD}What to Try First:{RESET}")
    print(f"  {YELLOW}{result.what_to_try_first}{RESET}\n")

    print(f"  Search retries used: {result.retry_count}/2")
    print(f"{BOLD}{CYAN}{'='*60}{RESET}\n")
