"""Decide what a message is asking for, using simple rules (no LLM call).

Routing without the LLM keeps every message at one model call, which
matters once many people share the same Groq quota.
"""

import re

# Lines that look like Python (or most languages people paste for DSA).
_CODE_LINE = re.compile(
    r"^\s*(def |class |return\b|for .+:|while .+:|if .+:|elif .+:|else:|import |from \S+ import"
    r"|#include|public |private |int |vector<|function |const |let |var )"
)
_HINT = re.compile(r"\b(hint|hints|stuck|clue|nudge|help me|no idea|give up)\b", re.IGNORECASE)
_PROBLEM = re.compile(r"\b(?:problem|question|q|p)\s*#?\s*([1-3])\b", re.IGNORECASE)


def looks_like_code(text: str) -> bool:
    """True for a fenced block, or 2+ lines that look like code."""
    if "```" in text:
        return True
    lines = text.strip().splitlines()
    code_lines = sum(1 for line in lines if _CODE_LINE.match(line))
    indented = sum(1 for line in lines if line.startswith(("    ", "\t")))
    return code_lines >= 2 or (code_lines >= 1 and indented >= 1)


def wants_hint(text: str) -> bool:
    return bool(_HINT.search(text))


def problem_number(text: str) -> int | None:
    """'hint for problem 2' -> 2. None when no problem is named."""
    match = _PROBLEM.search(text)
    return int(match.group(1)) if match else None


def route(text: str, quiz_open: bool) -> str:
    """One of: 'review', 'quiz', 'hint', 'answer'.

    Code always goes to review, even mid-quiz, because a pasted solution
    is clearly not a quiz answer.
    """
    if looks_like_code(text):
        return "review"
    if quiz_open:
        return "quiz"
    if wants_hint(text):
        return "hint"
    return "answer"
