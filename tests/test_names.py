"""Name matching: the rules every ownership and dedupe check leans on."""
import pytest

from app import names


@pytest.mark.parametrize(
    "credit, parts",
    [
        ("Aesop Rock × Blockhead", ["Aesop Rock", "Blockhead"]),
        ("Aesop Rock and Blockhead", ["Aesop Rock", "Blockhead"]),
        ("MarQ Spekt & Blockhead", ["MarQ Spekt", "Blockhead"]),
        # "X and the Y" is one band, not a pairing.
        ("Nick Cave and the Bad Seeds", []),
        ("Blockhead", []),
    ],
)
def test_split_credit(credit, parts):
    assert names.split_credit(credit) == parts


def test_tokens_fold_case_accents_and_apostrophes():
    assert names.tokens("Nature’s Pill") == names.tokens("nature's pill")
    assert names.tokens("Café Tacvba") == names.tokens("cafe tacvba")


@pytest.mark.parametrize(
    "a, b, same",
    [
        ("The White Panda", "White Panda", True),
        ("Simon & Garfunkel", "Simon and Garfunkel", True),
        ("High", "High - EP", True),
        ("High", "High Times", False),
        ("!!!", "!!!", True),
        ("!!!", "???", False),
    ],
)
def test_same_name(a, b, same):
    assert names.same_name(a, b) is same
