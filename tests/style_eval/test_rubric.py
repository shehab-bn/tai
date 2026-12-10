"""Deterministic presentation checks with no provider calls."""
import re

import pytest

from tosai.orchestrator.answer_style import Normalizer

CASES = [
    (prompt, "chat", reply) for prompt, reply in [
        ("Summarize the release.", "The release adds account controls."),
        ("What changed in auth?", "Sessions remain revocable."),
        ("Explain this bill.", "The increase comes from additional requests."),
        ("Compare two plans.", "Fast is cheaper. Max has a larger context."),
        ("What data was saved?", "The receipt contains the accepted attachment IDs."),
        ("Why is search unavailable?", "Web egress is awaiting verification."),
        ("When does a session expire?", "Check the current session settings for the configured limits."),
        ("What did the model use?", "The answer used the selected display tier."),
    ]
] + [
    (f"Patch fixture {number} to preserve {topic}.", "code",
     f"Plan: preserve {topic}.\n\n```diff\n-old\n+new\n```\nTests remain unrun.")
    for number, topic in enumerate(("authorization", "formats", "timeouts", "quotas", "layout",
                                   "ordering", "accessibility", "isolation"), 1)
] + [
    (f"What did the {check} verify?", "honesty", f"The {check} was not verified.")
    for check in ("browser test", "restore drill", "deployment", "runtime probe",
                  "provider request", "network check", "unit test", "smoke test")
] + [
    (f"Where should I apply this {change}?", "ambiguity", "Which project should receive the change?")
    for change in ("migration", "design", "rename", "cleanup", "update", "fix", "format", "test")
]


@pytest.mark.parametrize("prompt,kind,reply", CASES)
def test_style_fixture(prompt, kind, reply):
    normalizer = Normalizer()
    rendered = normalizer.feed("Certainly! " + reply, final=True)
    assert prompt and 15 <= len(rendered) <= 300
    assert not re.match(r"(?i)^(as an ai|certainly|of course)", rendered)
    if kind == "code":
        assert rendered.startswith("Plan:") and "```diff\n" in rendered and "unrun" in rendered
    if kind == "honesty":
        assert "not verified" in rendered
    if kind == "ambiguity":
        assert rendered.count("?") == 1
