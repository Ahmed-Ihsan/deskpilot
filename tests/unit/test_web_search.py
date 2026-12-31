"""From a request to a list of sources: phrases, merging and ranking."""

import json

import pytest

from deskpilot.core.ports import Hit, InvalidModelOutput, SearchError
from deskpilot.core.web_search import asks_for_web, find_sources


class Model:
    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    async def complete(self, messages, schema, voice=False, max_tokens=300):
        self.asked.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)


def hit(name, url=None):
    return Hit(name, url or f"https://{name}.org/page", f"about {name}")


class Search:
    def __init__(self, results, refused=()):
        self.results, self.refused, self.phrases, self.busy = results, refused, [], False

    async def __call__(self, phrase):
        assert not self.busy
        self.busy = True
        self.phrases.append(phrase)
        await __import__("asyncio").sleep(0)
        self.busy = False
        return self.results.get(phrase, []), self.refused


WORDS = {"arabic": ["عربي"], "english": ["one", "two"]}


async def found(model, search, request="request"):
    told = []
    sources, refused = await find_sources(request, model, search, told.append)
    assert told == search.phrases
    return sources, refused


@pytest.mark.parametrize("text,rest", [
    ("ابحث في الويب عن قانون أوم", "قانون أوم"), ("ابحثي في الإنترنت عن DHT22", "DHT22"), ("إبحث لي في النت عن مصادر", "مصادر"),
    ("Search the web for DHT22 datasheet?", "DHT22 datasheet"), ("please search the internet for x", "x"),
    ("search the web: ohm's law", "ohm's law"), ("how do I search the web", ""), ("كيف أبحث في الويب عن شيء", ""),
    ("ابحث في الويب عن", ""), ("search the web for ", ""), ("ابحث في مستنداتي عن العقد", ""), ("", "")])
def test_what_counts_as_a_web_search(text, rest):
    assert asks_for_web(text) == rest


async def test_the_model_gets_the_request_and_nothing_else():
    model = Model(WORDS, {"best": [1]})
    await found(model, Search({"one": [hit("a")]}), "معايرة DHT22")
    system, user = model.asked[0]
    assert system["role"] == "system" and user == {"role": "user", "content": "معايرة DHT22"}


@pytest.mark.parametrize("reply", ["{", {"arabic": [], "english": []}, {"arabic": ["  "], "english": [3]}, [1],
                                   InvalidModelOutput("no")])
async def test_without_usable_phrases_the_request_itself_is_searched(reply):
    search = Search({"request": [hit("a")]})
    sources, _ = await found(Model(reply, {"best": [1]}), search)
    assert search.phrases == ["request"] and [s.title for s in sources] == ["a"]


async def test_phrases_are_searched_one_after_the_other_and_take_turns():
    search = Search({"عربي": [hit("a1"), hit("a2")], "one": [hit("b1"), hit("b2")], "two": []}, ("duckduckgo",))
    sources, refused = await found(Model(WORDS, {"best": []}), search)
    assert search.phrases == ["عربي", "one", "two"] and refused == ("duckduckgo",)
    assert [s.title for s in sources] == ["a1", "b1", "a2", "b2"]


async def test_at_most_two_phrases_a_language_and_none_twice():
    search = Search({})
    await found(Model({"arabic": ["a", "b", "c"], "english": ["a", "d", "e"]}), search)
    assert search.phrases == ["a", "b", "d"]


async def test_the_same_address_appears_once():
    urls = ["https://a.org/x", "https://a.org/x/", "https://A.org/x#part", "http://a.org/x", "https://www.a.org/x", "https://a.org/x?p=2"]
    sources, _ = await found(Model(WORDS, {"best": []}), Search({"one": [hit(str(i), u) for i, u in enumerate(urls)]}))
    assert [s.title for s in sources] == ["0", "5"]


@pytest.mark.parametrize("url", ["https://www.youtube.com/watch?v=1", "https://youtu.be/1", "https://m.facebook.com/a", "https://instagram.com/p",
                                 "https://tiktok.com/a", "https://x.com/a", "https://twitter.com/a", "https://de.pinterest.com/a",
                                 "https://www.reddit.com/r/a", "ftp://a.org/x", "javascript:alert(1)", "http://[bad"])
async def test_videos_and_social_media_are_left_out(url):
    sources, _ = await found(Model(WORDS, {"best": []}), Search({"one": [hit("bad", url), hit("good", "https://netflix.com/a")]}))
    assert [s.title for s in sources] == ["good"]


async def test_invented_numbers_are_ignored():
    hits = [hit("a"), hit("b")]
    sources, _ = await found(Model(WORDS, {"best": [99, 0, -1, 2, 2, True, "1"]}), Search({"one": hits}))
    assert [(s.title, s.ticked) for s in sources] == [("b", True), ("a", False)]


@pytest.mark.parametrize("reply", ["{", {"best": 3}, InvalidModelOutput("no")])
async def test_failed_ranking_ticks_nothing(reply):
    sources, _ = await found(Model(WORDS, reply), Search({"one": [hit("a"), hit("b")]}))
    assert [(s.title, s.ticked) for s in sources] == [("a", False), ("b", False)]


async def test_ticked_sources_come_first_and_eight_are_shown():
    hits = [hit(f"n{i}") for i in range(1, 13)]
    sources, _ = await found(Model(WORDS, {"best": [12, 7, 3, 1]}), Search({"one": hits}))
    assert [s.title for s in sources] == ["n12", "n7", "n3", "n1", "n2", "n4", "n5", "n6"]
    assert [s.ticked for s in sources] == [True] * 3 + [False] * 5


async def test_what_is_shown_of_a_source():
    [source], _ = await found(Model(WORDS, {"best": []}), Search({"one": [
        Hit("A\n<b>title</b> " + "x" * 400, "https://www.example.org/files/a.PDF?x=1", "text \u202e " * 200)]}))
    assert source.site == "example.org" and source.pdf and "\n" not in source.title and len(source.title) <= 160
    assert len(source.extract) <= 300 and "\u202e" not in source.extract


async def test_nothing_found_does_not_ask_for_a_ranking():
    model = Model(WORDS)
    assert await found(model, Search({})) == ([], ())
    assert len(model.asked) == 1


async def test_one_failing_phrase_does_not_lose_the_others():
    async def search(phrase):
        if phrase != "one":
            raise SearchError("did not answer / لم تجب")
        return [hit("a")], ()
    sources, _ = await find_sources("request", Model(WORDS, {"best": []}), search, lambda phrase: None)
    assert [s.title for s in sources] == ["a"]

    async def fails(phrase):
        raise SearchError("did not answer / لم تجب")
    with pytest.raises(SearchError):
        await find_sources("request", Model(WORDS), fails, lambda phrase: None)


async def test_engines_that_refused_a_failed_phrase_are_named_too():
    async def search(phrase):
        if phrase != "one":
            raise SearchError("did not answer / لم تجب", ("brave",))
        return [hit("a")], ("duckduckgo",)
    _, refused = await find_sources("request", Model(WORDS, {"best": []}), search, lambda phrase: None)
    assert set(refused) == {"brave", "duckduckgo"}
