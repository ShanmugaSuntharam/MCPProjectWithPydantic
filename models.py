from __future__ import annotations

from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


# ── Error classification ───────────────────────────────────────────────────────

class ErrorType(str, Enum):
    dependency    = "dependency"
    configuration = "configuration"
    logic_bug     = "logic/code bug"
    environment   = "environment"
    unknown       = "unknown"


class ReasoningType(str, Enum):
    extraction  = "extraction"
    planning    = "planning"
    lookup      = "lookup"
    elimination = "elimination"
    inference   = "inference"


class Confidence(str, Enum):
    high   = "High"
    medium = "Medium"
    low    = "Low"


# ── Input ─────────────────────────────────────────────────────────────────────

class ErrorInput(BaseModel):
    error_message : str            = Field(..., description="The raw error message or stack trace")
    language      : Optional[str]  = Field(None, description="Programming language (e.g. Python, JavaScript)")
    framework     : Optional[str]  = Field(None, description="Library or framework (e.g. FastAPI, React)")
    version       : Optional[str]  = Field(None, description="Version of language or framework")
    extra_context : Optional[str]  = Field(None, description="Additional context the user provides")


# ── Intermediate structures ────────────────────────────────────────────────────

class ErrorClassification(BaseModel):
    error_type     : ErrorType     = Field(..., description="Classified error category")
    reasoning_type : ReasoningType = Field(ReasoningType.extraction, description="Reasoning type used")
    one_line       : str           = Field(..., description="One-line description of likely cause")
    classification_reason: str     = Field(..., description="Why this classification was chosen")


class Fix(BaseModel):
    title      : str        = Field(..., description="Short fix title")
    steps      : str        = Field(..., description="Specific steps to apply the fix")
    source_url : str        = Field(..., description="URL source for this fix")
    confidence : Confidence = Field(..., description="Confidence level")
    rank_reason: str        = Field(..., description="Why this fix is ranked at this position")


class SelfCheck(BaseModel):
    fix_addresses_root_cause   : bool         = Field(..., description="Does the fix address the identified root cause?")
    source_recent_and_credible : bool         = Field(..., description="Is the source recent (<3 years) and credible?")
    assumptions                : list[str]    = Field(default_factory=list, description="Assumptions made; empty if none")


# ── Final output ──────────────────────────────────────────────────────────────

class DebugResult(BaseModel):
    classification  : ErrorClassification = Field(..., description="Error classification details")
    root_cause      : str                 = Field(..., description="2-3 sentence root cause explanation with reasoning")
    fixes           : list[Fix]           = Field(..., description="Ranked list of fixes")
    self_check      : SelfCheck           = Field(..., description="Self-verification results")
    what_to_try_first: str                = Field(..., description="Top recommendation with reasoning")
    retry_count     : int                 = Field(0, description="Number of search retries performed")
    turn_number     : int                 = Field(1, description="Conversation turn this result belongs to")


# ── Prompt conformance ────────────────────────────────────────────────────────

class CriterionResult(BaseModel):
    criterion   : str  = Field(..., description="Criterion name")
    passed      : bool = Field(..., description="Whether the criterion is met")
    evidence    : str  = Field(..., description="Quote or reason supporting the result")


class ConformanceReport(BaseModel):
    explicit_reasoning    : CriterionResult
    structured_output     : CriterionResult
    tool_separation       : CriterionResult
    conversation_loop     : CriterionResult
    instructional_framing : CriterionResult
    internal_self_checks  : CriterionResult
    reasoning_type_awareness: CriterionResult
    fallbacks             : CriterionResult
    overall_clarity       : CriterionResult
    score                 : int  = Field(..., description="Number of criteria passed out of 9")
    verdict               : str  = Field(..., description="Overall verdict string")

    def passed_count(self) -> int:
        fields = [
            self.explicit_reasoning, self.structured_output, self.tool_separation,
            self.conversation_loop, self.instructional_framing, self.internal_self_checks,
            self.reasoning_type_awareness, self.fallbacks, self.overall_clarity,
        ]
        return sum(1 for f in fields if f.passed)
