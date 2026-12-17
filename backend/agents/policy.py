"""The credit union's policy documents: the corpus the writer retrieves from and quotes.

Each document in policies/ is a short markdown file: metadata, one quotable rule as a
blockquote, and a line or two of context. Rule 2 is the brief's own example, word for word.

Retrieval is by the facts the code decided (agents.writer.applicable_rules), not by
similarity: with seven documents, picking the rule that justifies a money decision stays
deterministic and testable. The writer only sees the retrieved documents, and find_rule()
checks its quote, so a made-up, reworded or unretrieved rule never reaches the member.
shortcut: no embeddings; add a vector index when the corpus outgrows a dozen documents.
"""

import re
from dataclasses import dataclass
from pathlib import Path

POLICIES = Path(__file__).parent / "policies"
_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.S)


@dataclass(frozen=True)
class Rule:
    key: str  # what the rule is about, so code can retrieve it for a verdict
    quote: str  # the sentence the writer must copy word for word
    source: str  # "Fee refund policy, section 2"
    text: str  # context that helps the writer explain, never quoted
    section: int


def load_policies(folder: Path) -> list[Rule]:
    """Every document in the folder, in section order. A malformed one fails loudly."""
    rules = []
    for path in sorted(folder.glob("*.md")):
        match = _FRONT_MATTER.match(path.read_text(encoding="utf-8").replace("\r\n", "\n"))
        meta = dict(line.split(":", 1) for line in (match.group(1).splitlines() if match else []))
        meta = {k.strip(): v.strip() for k, v in meta.items()}
        body = match.group(2) if match else ""
        quotes = [line[1:].strip() for line in body.splitlines() if line.startswith(">")]
        context = " ".join(line for line in body.splitlines() if line and line[0] != ">")
        if len(quotes) != 1 or not {"key", "title", "section"} <= meta.keys():
            raise ValueError(f"{path.name} needs key, title, section and one quoted rule")
        source = f"{meta['title']}, section {meta['section']}"
        rules.append(Rule(meta["key"], quotes[0], source, context, int(meta["section"])))
    return sorted(rules, key=lambda rule: rule.section)


RULES = load_policies(POLICIES)


def retrieve(keys: set[str]) -> list[Rule]:
    """The documents for these rule keys, in section order."""
    return [rule for rule in RULES if rule.key in keys]


def find_rule(quote: str) -> Rule | None:
    """The rule this quote copies exactly (spacing, quote marks and a leading ">" aside)."""
    wanted = " ".join(quote.split()).lstrip("> ").strip("\"' ")
    return next((rule for rule in RULES if rule.quote == wanted), None)
