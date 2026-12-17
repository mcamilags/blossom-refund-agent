"""The policy documents the writer retrieves and quotes."""

from pathlib import Path

import pytest
from agents.policy import RULES, find_rule, load_policies, retrieve
from agents.rules import Check, Verdict
from agents.writer import applicable_rules

BRIEF = "Members in good standing can get up to 2 fee refunds a year."


def test_the_corpus_has_five_to_ten_documents_with_unique_keys() -> None:
    assert 5 <= len(RULES) <= 10
    assert len({r.key for r in RULES}) == len(RULES)
    assert all(r.quote and r.source and r.text for r in RULES)


def test_the_brief_rule_is_quoted_word_for_word() -> None:
    rule = find_rule(BRIEF)
    assert rule is not None and rule.source == "Fee refund policy, section 2"


def test_every_rule_the_code_can_ask_for_has_a_document() -> None:
    keys = {r.key for r in RULES}
    for kind in ("refund", "exception", "decline"):
        for failed in ((), ("order",), ("debt",), ("limit",)):
            for supervisor in (False, True):
                checks = [Check(k, k, "fail", "") for k in failed]
                verdict = Verdict(kind, "", "", supervisor, checks)
                assert applicable_rules(verdict) <= keys


def test_retrieve_returns_only_the_asked_documents_in_section_order() -> None:
    found = retrieve({"refund_count", "refund_limit"})
    assert [r.key for r in found] == ["refund_limit", "refund_count"]
    assert retrieve(set()) == []


def test_a_document_without_one_quotable_rule_is_refused(tmp_path: Path) -> None:
    (tmp_path / "bad.md").write_text("---\nkey: x\ntitle: T\nsection: 1\n---\nNo quote here.\n")
    with pytest.raises(ValueError, match="bad.md"):
        load_policies(tmp_path)


def test_markdown_quote_marks_are_formatting_not_content() -> None:
    """The model sometimes copies the document's "> ". The words must still match exactly."""
    assert find_rule(f"> {BRIEF}") is not None
    assert find_rule(f'> "{BRIEF}"') is not None
    assert find_rule("> Members in good standing can get up to 3 fee refunds a year.") is None
