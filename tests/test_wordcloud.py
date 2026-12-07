import pytest

from agents.extractor import wordcloud
from agents.extractor.dashboard_cli import _dispatch


def test_extract_word_cloud_counts_phrases_once_per_entry(monkeypatch):
    class FakeKeyBERT:
        def extract_keywords(self, documents, **kwargs):
            assert documents == ["texto", "outro texto"]
            assert "de" in kwargs["stop_words"]
            return [
                [("amizade", 0.8), ("amizade", 0.7), ("boa amizade", 0.5)],
                [("amizade", 0.4), ("resiliência", 0.9)],
            ]

    monkeypatch.setattr(wordcloud, "_create_keybert", FakeKeyBERT)

    result = wordcloud.extract_word_cloud(
        [
            {"text": "  texto  "},
            {"text": "a e de"},
            {"text": "outro texto"},
            {"text": "   "},
        ]
    )

    assert result == {
        "entryCount": 3,
        "words": [
            {"word": "amizade", "count": 2},
            {"word": "resiliência", "count": 1},
            {"word": "boa amizade", "count": 1},
        ],
    }


def test_extract_word_cloud_skips_model_for_only_stop_words(monkeypatch):
    def fail_if_created():
        pytest.fail("KeyBERT must not load when there are no candidate words")

    monkeypatch.setattr(wordcloud, "_create_keybert", fail_if_created)

    assert wordcloud.extract_word_cloud([{"text": "a e de"}]) == {
        "entryCount": 1,
        "words": [],
    }


def test_dashboard_cli_dispatches_word_cloud():
    assert _dispatch("word-cloud", {"entries": []}) == {"entryCount": 0, "words": []}
