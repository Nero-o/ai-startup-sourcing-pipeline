import httpx
import pytest

from startup_sourcing.sources.http import HttpError, get_json
from startup_sourcing.sources.opencorporates import OpenCorporatesSource, describe_company
from startup_sourcing.sources.replay import ReplaySource
from startup_sourcing.storage import layer_path, read_jsonl, write_jsonl
from tests.conftest import FIXED_NOW, FIXED_TODAY, opencorporates_transport


def make_source(calls=None, **kwargs) -> OpenCorporatesSource:
    return OpenCorporatesSource(
        theme="space",
        api_token="secret-token",
        client=httpx.Client(transport=opencorporates_transport(calls)),
        today=lambda: FIXED_TODAY,
        now=lambda: FIXED_NOW,
        sleep=lambda _: None,
        **kwargs,
    )


def test_fetch_paginates_and_stops_at_total_pages():
    calls: list[httpx.Request] = []
    pages = make_source(calls, max_pages=5).fetch()
    space_calls = [c for c in calls if c.url.params["q"] == "space"]
    assert [int(c.url.params["page"]) for c in space_calls] == [1, 2]
    # 2 pages for "space" + 1 empty page for each of the 3 other keywords
    assert len(pages) == 5


def test_fetch_respects_max_pages():
    calls: list[httpx.Request] = []
    make_source(calls, max_pages=1).fetch()
    assert all(c.url.params["page"] == "1" for c in calls)


def test_fetch_sends_filters_and_never_stores_token():
    calls: list[httpx.Request] = []
    pages = make_source(calls).fetch()
    first = calls[0].url.params
    assert first["api_token"] == "secret-token"
    assert first["inactive"] == "false"
    assert first["incorporation_date"] == "2020-12-14:"
    for page in pages:
        assert "api_token" not in page["request"]["params"]
        assert "secret-token" not in str(page)


def test_raw_page_body_is_untouched(oc_pages):
    pages = make_source().fetch()
    assert pages[0]["body"] == oc_pages[0]
    assert pages[0]["fetched_at"] == FIXED_NOW.isoformat()


def test_parse_maps_fields(oc_pages):
    source = make_source()
    candidates = source.parse(source.fetch())
    assert len(candidates) == 6  # parse does not filter; validation is transform's job
    first = candidates[0]
    assert first["name"] == "ORBITAL DYNAMICS LTD"
    assert first["domain"] is None
    assert first["url"] == "https://opencorporates.com/companies/gb/13950001"
    assert first["source"] == "opencorporates"
    assert "Manufacture of air and spacecraft" in first["description"]


def test_describe_company_handles_sparse_records():
    assert describe_company({"name": "Bare Name"}) is None
    assert describe_company({"name": "Acme Inc.", "company_type": "Corporation"}) == (
        "Acme Inc. Corporation."
    )
    text = describe_company(
        {
            "name": "X",
            "company_type": "LLC",
            "jurisdiction_code": "us_de",
            "industry_codes": [{"industry_code": {"description": "Satellite telecommunications"}}],
        }
    )
    assert text == "X. LLC, registered in us_de. Industry: Satellite telecommunications."


def test_requires_credentials():
    with pytest.raises(ValueError, match="OPENCORPORATES_API_TOKEN"):
        OpenCorporatesSource(theme="space")


def test_rapidapi_mode_uses_headers_not_token():
    calls: list[httpx.Request] = []
    OpenCorporatesSource(
        theme="space",
        rapidapi_key="rk",
        rapidapi_host="oc.example-rapidapi.com",
        client=httpx.Client(transport=opencorporates_transport(calls)),
        sleep=lambda _: None,
        max_pages=1,
    ).fetch()
    assert calls[0].url.host == "oc.example-rapidapi.com"
    assert calls[0].headers["x-rapidapi-key"] == "rk"
    assert "api_token" not in calls[0].url.params


def test_raw_layer_roundtrip_and_replay(tmp_path):
    source = make_source()
    pages = source.fetch()
    path = layer_path(tmp_path, "raw", FIXED_TODAY)
    assert path.name == "raw_20261214.jsonl"
    write_jsonl(path, pages)
    assert read_jsonl(path) == pages
    replay = ReplaySource(path)
    assert replay.parse(replay.fetch()) == source.parse(pages)


# --- retry / backoff -------------------------------------------------------


def flaky_client(statuses: list[int], headers=None) -> tuple[httpx.Client, list[int]]:
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        status = statuses[min(len(seen), len(statuses) - 1)]
        seen.append(status)
        return httpx.Response(status, json={"ok": status == 200}, headers=headers or {})

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_retries_then_succeeds_with_exponential_backoff():
    client, seen = flaky_client([503, 429, 200])
    sleeps: list[float] = []
    status, body = get_json(client, "https://x.test", sleep=sleeps.append)
    assert (status, body, seen) == (200, {"ok": True}, [503, 429, 200])
    assert sleeps == [1.0, 2.0]


def test_honours_retry_after_header():
    client, _ = flaky_client([429, 200], headers={"Retry-After": "7"})
    sleeps: list[float] = []
    get_json(client, "https://x.test", sleep=sleeps.append)
    assert sleeps == [7.0]


def test_gives_up_after_max_attempts():
    client, seen = flaky_client([503])
    with pytest.raises(HttpError) as exc:
        get_json(client, "https://x.test", max_attempts=3, sleep=lambda _: None)
    assert exc.value.status == 503
    assert len(seen) == 3


def test_does_not_retry_client_errors():
    client, seen = flaky_client([401])
    with pytest.raises(HttpError):
        get_json(client, "https://x.test", sleep=lambda _: None)
    assert seen == [401]


def test_retries_transport_errors():
    attempts = []

    def handler(request):
        attempts.append(1)
        if len(attempts) < 2:
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(200, json={})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert get_json(client, "https://x.test", sleep=lambda _: None) == (200, {})
