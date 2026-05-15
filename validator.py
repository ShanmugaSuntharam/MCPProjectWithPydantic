"""
Prompt conformance validator.
Checks a system prompt against the 9 criteria from consistency_checks.md
and returns a ConformanceReport with pass/fail per criterion.
"""

import re
from models import ConformanceReport, CriterionResult


def _has(prompt: str, *patterns: str) -> tuple[bool, str]:
    """Return (True, matched_snippet) if any pattern is found in the prompt."""
    for pat in patterns:
        match = re.search(pat, prompt, re.IGNORECASE)
        if match:
            start = max(0, match.start() - 20)
            end   = min(len(prompt), match.end() + 40)
            return True, f'...{prompt[start:end].strip()}...'
    return False, "No matching pattern found."


def validate_prompt(prompt: str) -> ConformanceReport:
    # 1. Explicit Reasoning Instructions
    passed1, ev1 = _has(
        prompt,
        r"think step.by.step",
        r"state your thinking",
        r"my reasoning",
        r"explain your thinking",
        r"reason before",
    )

    # 2. Structured Output Format
    passed2, ev2 = _has(
        prompt,
        r"###\s+Error Classification",
        r"###\s+Fixes",
        r"Confidence:\s*(High|Medium|Low)",
        r"Return exactly this structure",
    )

    # 3. Separation of Reasoning and Tools
    passed3, ev3 = _has(
        prompt,
        r"Step 1.+Parse",
        r"Step 3.+Search and Fetch",
        r"reasoning type:\s*(extraction|lookup|planning)",
        r"when to calculate|when to reason|clearly separated",
    )

    # 4. Conversation Loop Support
    passed4, ev4 = _has(
        prompt,
        r"Multi.Turn Context",
        r"follow.up",
        r"re.classify",
        r"update your.+context",
        r"earlier turns",
    )

    # 5. Instructional Framing
    passed5, ev5 = _has(
        prompt,
        r"Return exactly this structure",
        r"\[Fix title\]",
        r"\[type\]",
        r"template|format to follow|exactly this",
    )

    # 6. Internal Self-Checks
    passed6, ev6 = _has(
        prompt,
        r"Self.Check",
        r"verify.{0,30}(fix|root cause)",
        r"sanity.check",
        r"self.verif",
        r"check fails.{0,30}go back",
    )

    # 7. Reasoning Type Awareness
    passed7, ev7 = _has(
        prompt,
        r"Reasoning type:\s*(extraction|lookup|planning|elimination|inference)",
        r"tag.{0,20}reasoning",
        r"extraction\s*\|\s*planning\s*\|\s*lookup",
    )

    # 8. Error Handling / Fallbacks
    passed8, ev8 = _has(
        prompt,
        r"max 2 retr",
        r"say so clearly",
        r"cannot find|no solution",
        r"ask one clarifying question",
        r"if.{0,30}uncertain",
    )

    # 9. Overall Clarity
    clear_markers = [
        r"Step \d+",
        r"##\s+Rules",
        r"My reasoning",
        r"Confidence:",
    ]
    found_clarity = sum(1 for p in clear_markers if re.search(p, prompt, re.IGNORECASE))
    passed9  = found_clarity >= 3
    ev9 = f"Found {found_clarity}/4 clarity markers (steps, rules, reasoning, confidence)."

    criteria = [
        passed1, passed2, passed3, passed4,
        passed5, passed6, passed7, passed8, passed9,
    ]
    score = sum(criteria)

    report = ConformanceReport(
        explicit_reasoning=CriterionResult(
            criterion="Explicit Reasoning Instructions",
            passed=passed1, evidence=ev1,
        ),
        structured_output=CriterionResult(
            criterion="Structured Output Format",
            passed=passed2, evidence=ev2,
        ),
        tool_separation=CriterionResult(
            criterion="Separation of Reasoning and Tools",
            passed=passed3, evidence=ev3,
        ),
        conversation_loop=CriterionResult(
            criterion="Conversation Loop Support",
            passed=passed4, evidence=ev4,
        ),
        instructional_framing=CriterionResult(
            criterion="Instructional Framing",
            passed=passed5, evidence=ev5,
        ),
        internal_self_checks=CriterionResult(
            criterion="Internal Self-Checks",
            passed=passed6, evidence=ev6,
        ),
        reasoning_type_awareness=CriterionResult(
            criterion="Reasoning Type Awareness",
            passed=passed7, evidence=ev7,
        ),
        fallbacks=CriterionResult(
            criterion="Error Handling / Fallbacks",
            passed=passed8, evidence=ev8,
        ),
        overall_clarity=CriterionResult(
            criterion="Overall Clarity and Robustness",
            passed=passed9, evidence=ev9,
        ),
        score=score,
        verdict="PASS — 100% conformance" if score == 9 else f"PARTIAL — {score}/9 criteria met",
    )
    return report


def print_conformance_report(report: ConformanceReport) -> None:
    GREEN  = "\033[92m"
    RED    = "\033[91m"
    YELLOW = "\033[93m"
    BOLD   = "\033[1m"
    RESET  = "\033[0m"
    CYAN   = "\033[96m"

    print(f"\n{BOLD}{CYAN}{'='*60}{RESET}")
    print(f"{BOLD}{CYAN}  PROMPT CONFORMANCE REPORT{RESET}")
    print(f"{BOLD}{CYAN}{'='*60}{RESET}\n")

    fields = [
        report.explicit_reasoning,
        report.structured_output,
        report.tool_separation,
        report.conversation_loop,
        report.instructional_framing,
        report.internal_self_checks,
        report.reasoning_type_awareness,
        report.fallbacks,
        report.overall_clarity,
    ]

    for i, field in enumerate(fields, 1):
        icon   = f"{GREEN}✅{RESET}" if field.passed else f"{RED}❌{RESET}"
        status = f"{GREEN}PASS{RESET}" if field.passed else f"{RED}FAIL{RESET}"
        print(f"  {i:>2}. {icon} {field.criterion:<38} [{status}]")
        print(f"       {YELLOW}{field.evidence}{RESET}\n")

    bar_filled = "█" * report.score
    bar_empty  = "░" * (9 - report.score)
    color = GREEN if report.score == 9 else YELLOW if report.score >= 6 else RED

    print(f"{BOLD}{CYAN}{'='*60}{RESET}")
    print(f"  Score : {color}{report.score}/9{RESET}  {color}{bar_filled}{bar_empty}{RESET}")
    print(f"  Verdict: {BOLD}{color}{report.verdict}{RESET}")
    print(f"{BOLD}{CYAN}{'='*60}{RESET}\n")
