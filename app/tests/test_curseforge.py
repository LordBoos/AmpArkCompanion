import json
import httpx
import pytest
import respx

from companion.curseforge import BASE_URL, CurseForge, CurseForgeError

MOD = {
    "id": 1, "name": "Dino", "summary": "s", "downloadCount": 5,
    "dateModified": "2026-12-22T00:17:03.95Z",
    "links": {"websiteUrl": "https://www.curseforge.com/x"},
    "authors": [{"name": "A"}, {"name": "B"}],
    "logo": {"url": "https://l/u.png", "thumbnailUrl": "https://l/t.png"},
    "screenshots": [{"url": "https://s/1.jpg"}],
    "categories": [{"name": "Creatures"}],
    "latestFiles": [{"fileDate": "2026-12-01T10:00:00Z"}, {"fileDate": "2026-12-17T20:47:16.093Z"}],
}


@pytest.fixture
async def cf(tmp_path):
    async with httpx.AsyncClient() as http:
        yield CurseForge("test-key", http, tmp_path)


@pytest.fixture
def mock():
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as m:
        m.get("/mods/search").respond(json={"data": [MOD], "pagination": {"totalCount": 7889}})
        m.get("/categories").respond(json={"data": [
            {"id": 6072, "name": "Mods", "isClass": True},
            {"id": 6080, "name": "Structures", "classId": 6072},
            {"id": 6074, "name": "Creatures", "classId": 6072}]})
        m.post("/mods").respond(json={"data": [MOD]})
        yield m


async def test_search_sends_game_id_and_key(cf, mock):
    mods, total = await cf.search("dino", 6074, "updated", 2)
    req = mock.calls.last.request
    assert req.headers["x-api-key"] == "test-key" and "gameId=83374" in str(req.url)
    assert "sortField=3" in str(req.url) and "sortOrder=desc" in str(req.url)
    assert "categoryId=6074" in str(req.url) and "searchFilter=dino" in str(req.url)
    assert total == 7889
    m = mods[0]
    assert (m.authors, m.logo_url, m.screenshots, m.categories) == (
        ["A", "B"], "https://l/u.png", ["https://s/1.jpg"], ["Creatures"])
    assert m.website_url.startswith("https://www.curseforge.com")
    assert m.latest_file_date.day == 17


async def test_search_clamps_window(cf, mock):
    await cf.search("", None, "newest", 10**6)
    url = mock.calls.last.request.url
    assert int(url.params["index"]) + int(url.params["pageSize"]) <= 10000
    assert int(url.params["pageSize"]) <= 50 and url.params["sortField"] == "11"


async def test_categories_excludes_class_sorted(cf, mock):
    assert await cf.categories() == [(6074, "Creatures"), (6080, "Structures")]


async def test_cache_hit_avoids_second_call(cf, mock):
    await cf.categories(); await cf.categories()
    assert mock.calls.call_count == 1


async def test_corrupt_cache_refetches(cf, mock, tmp_path):
    await cf.categories()
    for f in tmp_path.glob("*.json"):
        f.write_text("{not json")
    await cf.categories()
    assert mock.calls.call_count == 2


async def test_get_mods_omits_missing(cf, mock):
    assert set(await cf.get_mods([1, 999])) == {1}
    assert json.loads(mock.calls.last.request.content) == {"modIds": [1, 999]}


async def test_description_is_sanitized(cf, mock):
    mock.get("/mods/1/description").respond(json={"data":
        '<p>hi</p><script>alert(1)</script><a href="https://x" onclick="e()">l</a>'
        '<a href="javascript:x()">j</a><img src="https://i/a.png">'})
    html = await cf.description_html(1)
    assert "<script" not in html and "onclick" not in html and "javascript:" not in html
    assert 'rel="noopener' in html and "<img" in html


async def test_files_newest_first(cf, mock):
    mock.get("/mods/1/files").respond(json={"data": [
        {"displayName": "old", "fileDate": "2026-01-01T00:00:00Z"},
        {"displayName": "new", "fileDate": "2026-12-01T00:00:00Z"}]})
    assert [f.display_name for f in await cf.files(1)] == ["new", "old"]


@pytest.mark.parametrize("resp", [httpx.Response(500), httpx.Response(403), httpx.Response(404)])
async def test_http_errors(cf, mock, resp):
    mock.get("/mods/1/files").mock(return_value=resp)
    with pytest.raises(CurseForgeError):
        await cf.files(1)


async def test_network_error(cf, mock):
    mock.get("/mods/1/files").mock(side_effect=httpx.ConnectError("x"))
    with pytest.raises(CurseForgeError):
        await cf.files(1)


@pytest.mark.parametrize("method,args,route,payload", [
    ("search", ("x", None, "popularity", 0), ("get", "/mods/search"), {"data": [{"id": 1}]}),
    ("search", ("x", None, "popularity", 0), ("get", "/mods/search"), {"nodata": 1}),
    ("categories", (), ("get", "/categories"), {"data": [None]}),
    ("get_mods", ([1],), ("post", "/mods"), {"data": [{**MOD, "dateModified": "včera"}]}),
    ("files", (1,), ("get", "/mods/1/files"), {"data": [{"displayName": "x"}]}),
    ("description_html", (1,), ("get", "/mods/1/description"), {"data": 5}),
    ("search", ("x", None, "popularity", 0), ("get", "/mods/search"), []),
])
async def test_unexpected_shape_is_curseforge_error(cf, method, args, route, payload):
    with respx.mock(base_url=BASE_URL) as m:
        getattr(m, route[0])(route[1]).respond(json=payload)
        with pytest.raises(CurseForgeError):
            await getattr(cf, method)(*args)
