"""Renders what happened in a run, apart from what the model says happened."""

import unicodedata

from harnesslite.types import Denial, Facts, Outcome

BIDI_CONTROLS = {"LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI"}


def make_visible(text: str) -> str:
    """Show characters that could control the terminal or reverse text."""
    return "".join(_show_char(char) for char in text.replace("\r\n", "\n"))


def _show_char(char: str) -> str:
    is_control = unicodedata.category(char) == "Cc" and char not in "\n\t"
    reverses_text = unicodedata.bidirectional(char) in BIDI_CONTROLS
    if is_control or reverses_text:
        return ascii(char)[1:-1]
    return char


def make_exact(text: str) -> str:
    """Also show invisible characters and unusual spaces, for text to approve."""
    return "".join(_show_unprintable(char) for char in make_visible(text))


def _show_unprintable(char: str) -> str:
    if char.isprintable() or char in "\n\t":
        return char
    return ascii(char)[1:-1]


def render(facts: Facts, outcome: Outcome) -> str:
    lines = [
        "Facts, recorded by harnesslite:",
        *_fact_lines(facts),
        "Claims, written by the model and not checked:",
        *_claim_lines(outcome),
    ]
    return "\n".join(lines)


def _fact_lines(facts: Facts) -> list[str]:
    # repr shows a line break in a name, which could imitate another fact.
    files = ", ".join(repr(path) for path in facts.files_changed)
    lines = [f"  Files changed: {files or 'none'}"]
    lines += [f"  {_describe(denial)}" for denial in facts.denials]
    return [make_visible(line) for line in lines]


def _describe(denial: Denial) -> str:
    action = f"{denial.tool} on {denial.target!r}"
    if denial.by == "user":
        return f"Denied by the user: {action}"
    return f"Denied by a rule: {action} ({denial.reason})"


def _claim_lines(outcome: Outcome) -> list[str]:
    if not outcome.finished:
        return ["  The model provided no claims."]
    # Only after make_visible, because splitlines() drops some control characters.
    # It also splits at Unicode line breaks, so none can start a line without "|".
    return [f"  | {line}" for line in make_visible(outcome.text).splitlines()]
