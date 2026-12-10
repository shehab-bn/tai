import pytest

from tosai.core.brain_embeddings import embed


def test_embeddings_request_and_response_order():
    first = [1.0] + [0.0] * 1535
    second = [0.0, 1.0] + [0.0] * 1534

    def transport(url, *, headers, json):
        assert url == "https://api.openai.com/v1/embeddings"
        assert headers["Authorization"] == "Bearer fixture"
        assert json == {
            "model": "text-embedding-3-small", "dimensions": 1536, "input": ["a", "b"],
        }
        return {"data": [{"index": 1, "embedding": second}, {"index": 0, "embedding": first}]}

    assert embed(transport, "fixture", ["a", "b"]) == [first, second]


@pytest.mark.parametrize("key,texts", [("", ["a"]), ("fixture", [""]), ("fixture", ["é" * 2049])])
def test_embeddings_reject_bad_input_before_transport(key, texts):
    calls = []
    with pytest.raises(ValueError):
        embed(lambda *args, **kwargs: calls.append(args), key, texts)
    assert not calls


@pytest.mark.parametrize("response", [
    {"data": [{"index": 0, "embedding": [1.0]}]},
    {"data": [{"index": False, "embedding": [1.0] * 1536}]},
    {"data": [{"index": 0, "embedding": [float("nan")] * 1536}]},
])
def test_embeddings_reject_invalid_provider_response(response):
    with pytest.raises(ValueError, match="temporarily unavailable"):
        embed(lambda *args, **kwargs: response, "fixture", ["a"])
