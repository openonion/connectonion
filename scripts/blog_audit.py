#!/usr/bin/env python3
"""Audit dev-blog posts for AI language: the English half of the ai-language-fix scan.

    python scripts/blog_audit.py docs/blog/2026-12-22-a-post.md [more.md ...]

Each rule carries the number of the pattern it ports from ai-language-fix's scan.sh,
so a finding can be looked up there. ❌ fails the run; ⚠ is printed for a person to
judge. Code, inline code, quoted lines and text in double quotes are not scanned: a quote
is someone's words, or an example of the very phrase being discussed.
Exit 1 when any post has a ❌, so the blog gate fails with the lines to fix.
"""
import re
import sys
from pathlib import Path

FAIL, WARN = "❌", "⚠"
I = re.IGNORECASE

# (pattern number in ai-language-fix, level, what it is, regex, flags)
RULES = [
    ("#1", FAIL, "em dash", r"—|\s--\s", 0),
    ("#2", FAIL, "a question the post answers itself",
     r"\?\s+(The answer is\b|Simple[.:]|Because\b|No\.|Yes\.|Not quite|Not really|Turns out)|\b(the answer is simple|the short answer is|here'?s the thing)\b", I),
    ("#3", FAIL, "\"not X, it's Y\" turn",
     r"\b(it|this|that)(?: i|')s not (?:about |just |only |merely )?[^.;:!?]{1,50}[.;,]\s*(?:it|this|that)(?: i|')s\b"
     r"|\b(it|this|that) isn'?t (?:about |just |only )?[^.;:!?]{1,50}[.;,]\s*(?:it|this|that)(?: i|')s\b", I),
    ("#11", FAIL, "teaser transition",
     r"\b(sound familiar|here'?s where it gets interesting|but here'?s the (catch|twist|kicker)|plot twist|spoiler:|buckle up|let'?s dive in|let'?s unpack)\b", I),
    ("#13", FAIL, "AI stock phrase",
     r"\b(delve[sd]?|tapestry|testament to|game[- ]changer|paradigm shift|in today'?s (fast-paced|digital|ever-changing)|ever-evolving|"
     r"it'?s worth noting|needless to say|the real kicker|unlock(s|ed)? the (power|potential)|"
     r"seamless(ly)?|navigat(e|ing) the (complexities|landscape)|a (whole )?new level|supercharge[sd]?)\b", I),
    ("#16", FAIL, "negation list", r"\bno [^,.;]{1,25}, no [^,.;]{1,25}, (and )?no\b|\bnot [^,.;]{1,25}, not [^,.;]{1,25}, (and )?not\b", I),
    ("#40", FAIL, "closing heading", r"^#{1,4} *(conclusion|final thoughts|wrapping up|in closing|key takeaways|takeaways|the takeaway)\s*$", I),
    ("#43", FAIL, "pretend inside knowledge", r"\b(few people know|what most people don'?t (know|realize)|little[- ]known|you might not (know|expect))\b", I),
    ("#69d", FAIL, "cliché",
     r"\b(double-edged sword|tip of the iceberg|perfect storm|only time will tell|the rest is history|elephant in the room|"
     r"the writing (is|was) on the wall|a wake-up call|move the needle|low-hanging fruit)\b", I),
    ("#3b", WARN, "\"not X, but Y\"", r"\bnot (?:just |only |merely )?(?:a |an |the )?\w+(?: \w+){0,4}, but (?:a |an |the )?\w+", I),
    ("#12", WARN, "ellipsis", r"…|\.\.\.(?!\w)", 0),
    ("#13d", WARN, "emphasis ramp", r"\b(more importantly|the real (question|problem|issue) (is|was)|the problem is|crucially|notably|interestingly|ironically)\b", I),
    ("#13e", WARN, "hedge", r"\b(in a sense|in other words|arguably|it could be argued|to some extent|in many ways)\b", I),
    ("#31", WARN, "one-to-four-word paragraph", r"\A(?!#|\||[-*] |\d+\. )(?:\S+ ){0,3}\S+[.!]\Z", 0),
    ("#42", WARN, "staged surprise", r"\b(what surprised (me|us) most|surprisingly|to (my|our) surprise)\b", I),
    ("#50", WARN, "bold-label list", r"^\s*(?:[-*] )?\*\*[^*]{2,30}\*\*:", 0),
    ("#59", WARN, "\"X changed, Y didn't\" pair", r"\b\w+ changed[.;,] [^.]{0,30}\bdidn'?t\b", I),
    ("#70", WARN, "arc summary", r"\bfrom [^.,;]{2,25} to [^.,;]{2,25},? (and )?(then )?to [^.,;]{2,25}", I),
]


def prose(text: str) -> list[tuple[int, str]]:
    """(first line, paragraph) for what a reader reads as the author's prose. Wrapped lines
    are joined, so a phrase broken across two lines is still one phrase; a heading, a list
    item and a table row each stand alone."""
    paragraphs, fenced, start, open_lines = [], False, 0, []

    def close():
        if open_lines:
            text = re.sub(r"`[^`]*`", "`code`", " ".join(open_lines))
            paragraphs.append((start, re.sub(r'"[^"]*"|“[^”]*”', '"quote"', text)))
            open_lines.clear()

    for number, line in enumerate(text.splitlines(), 1):
        bare = line.strip()
        if bare.startswith(("```", "~~~")):
            fenced = not fenced
            close()
            continue
        if fenced or not bare or bare.startswith(">") or line.startswith("    "):
            close()
            continue
        if re.match(r"#|\||[-*] |\d+\. ", bare):
            close()
        if not open_lines:
            start = number
        open_lines.append(bare)
        if bare.startswith(("#", "|")):
            close()
    close()
    return paragraphs


def audit(path: Path) -> list[tuple[str, str, str, list[tuple[int, str]]]]:
    """Every rule with its hits in one post: (number, level, what, [(line, text), ...])."""
    lines = prose(path.read_text(encoding="utf-8"))
    found = []
    for number, level, what, pattern, flags in RULES:
        rule = re.compile(pattern, flags | re.MULTILINE)
        hits = [(n, _around(text, match)) for n, text in lines for match in rule.finditer(text)]
        found.append((number, level, what, hits))
    return found


def _around(text: str, match: re.Match) -> str:
    """The hit with a little of the sentence on either side."""
    return text[max(0, match.start() - 50):match.end() + 50].strip()


def report(path: Path) -> bool:
    """Print one post's audit; True when it has nothing that fails."""
    print(f"=== {path}")
    clean = True
    for number, level, what, hits in audit(path):
        if not hits:
            continue
        clean &= level != FAIL
        print(f"{level} {number} {what}: {len(hits)}")
        for line, text in hits[:3]:
            print(f"   line {line}: …{text}…")
    print("   no AI language found" if clean else "   fix the ❌ lines, then push again")
    return clean


def main(paths: list[str]) -> int:
    if not paths:
        print(__doc__.strip())
        return 2
    results = [report(Path(p)) for p in paths]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
