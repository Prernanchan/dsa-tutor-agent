"""Phase 4: turn a curriculum topic into a short daily lesson.

Try it from the project root:  python -m app.llm.lesson "BFS"
"""

import sys

from app.llm.client import chat

SYSTEM_PROMPT = """You are a friendly, precise DSA tutor teaching in Python 3.
The learner reads your lesson on a phone in Telegram, so:
- Plain text only. No Markdown headings, no bold, no tables.
- Use short lines. Put code in plain indented blocks.
- Keep the whole lesson under 3000 characters."""

LESSON_TEMPLATE = """Write today's lesson.

Day {day}: {topic} (difficulty: {difficulty})
Focus: {focus}
{weak_note}
Use exactly these sections, in this order, with these labels:

1) IDEA - the core idea in 3-5 simple sentences, and when to use it.
2) DIAGRAM - a small ASCII diagram showing it on a tiny example.
3) TEMPLATE - a short, correct, commented Python template.
4) PROBLEMS - 3 practice problems, easy to harder. For each: one-line
   statement, then "Hint:" with one nudge that does not give the answer.
5) CHECK - one quick question to test understanding (no answer)."""


def build_prompt(day: int, topic: str, focus: str, difficulty: str, weak: list[str]) -> str:
    """Fill in the template. Weak topics make the tutor add a short refresher."""
    weak_note = (
        f"The learner is weak at: {', '.join(weak)}. Where natural, connect "
        "today's topic to one of these in a sentence.\n"
        if weak
        else ""
    )
    return LESSON_TEMPLATE.format(
        day=day, topic=topic, focus=focus, difficulty=difficulty, weak_note=weak_note
    )


def generate_lesson(
    day: int, topic: str, focus: str, difficulty: str, weak: list[str] | None = None
) -> str:
    """Ask the LLM for a lesson and return it as plain text."""
    prompt = build_prompt(day, topic, focus, difficulty, weak or [])
    return chat(SYSTEM_PROMPT, prompt)


if __name__ == "__main__":
    topic = sys.argv[1] if len(sys.argv) > 1 else "BFS"
    print(generate_lesson(0, topic, f"Core ideas of {topic}", "easy"))
