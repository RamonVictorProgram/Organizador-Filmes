from pathlib import Path
import re
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.config import DEFAULT_DB_PATH, STATIC_DIR, TEMPLATES_DIR
from app.database import MovieRepository
from app.main import create_app


def _assert_security_headers(response, is_api: bool = True) -> None:
    assert "content-security-policy" in response.headers
    csp = response.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "style-src 'self'" in csp
    assert "img-src 'self' data:" in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp

    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"
    assert response.headers.get("referrer-policy") == "no-referrer"
    assert response.headers.get("cross-origin-opener-policy") == "same-origin"
    assert response.headers.get("cross-origin-resource-policy") == "same-origin"

    cache_control = response.headers.get("cache-control", "")
    if is_api:
        assert "no-store" in cache_control
        assert response.headers.get("pragma") == "no-cache"
    else:
        assert "no-cache" in cache_control


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "test_movies.db"
    app = create_app(db_path=db_file, rate_limit_requests=100, rate_limit_window_seconds=60)
    with TestClient(app) as test_client:
        yield test_client


def test_index_serves_clean_html_with_security_headers(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Organizador de Filmes" in response.text
    _assert_security_headers(response, is_api=False)


def test_crud_flow_with_integer_and_one_decimal_ratings(client: TestClient) -> None:
    r1 = client.post("/api/movies", json={"title": "Cidade de Deus", "rating": 95})
    assert r1.status_code == 201
    movie1 = r1.json()["movie"]
    assert movie1["title"] == "Cidade de Deus"
    assert movie1["rating"] == 95.0
    _assert_security_headers(r1)

    r2 = client.post("/api/movies", json={"title": "Parasita", "rating": 92.5})
    assert r2.status_code == 201
    assert r2.json()["movie"]["rating"] == 92.5

    r_zero = client.post("/api/movies", json={"title": "Teste Zero", "rating": 0})
    assert r_zero.status_code == 201
    assert r_zero.json()["movie"]["rating"] == 0.0

    r_hundred = client.post("/api/movies", json={"title": "Obra Prima", "rating": 100})
    assert r_hundred.status_code == 201
    assert r_hundred.json()["movie"]["rating"] == 100.0

    r_half = client.post("/api/movies", json={"title": "Quase Zero", "rating": 0.5})
    assert r_half.status_code == 201
    assert r_half.json()["movie"]["rating"] == 0.5

    listed = client.get("/api/movies")
    assert listed.status_code == 200
    data = listed.json()
    assert data["total"] == 5
    assert [m["rating"] for m in data["movies"]] == [100.0, 95.0, 92.5, 0.5, 0.0]
    _assert_security_headers(listed)

    updated = client.patch(f"/api/movies/{movie1['id']}", json={"rating": 98.5})
    assert updated.status_code == 200
    assert updated.json()["movie"]["rating"] == 98.5
    _assert_security_headers(updated)

    replaced = client.put(f"/api/movies/{movie1['id']}", json={"rating": 99})
    assert replaced.status_code == 200
    assert replaced.json()["movie"]["rating"] == 99.0
    _assert_security_headers(replaced)

    deleted = client.delete(
        f"/api/movies/{movie1['id']}",
        headers={"Content-Type": "application/json"},
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "id": movie1["id"]}

    missing_patch = client.patch(f"/api/movies/{movie1['id']}", json={"rating": 80})
    assert missing_patch.status_code == 404
    _assert_security_headers(missing_patch)

    missing_delete = client.delete(
        f"/api/movies/{movie1['id']}",
        headers={"Content-Type": "application/json"},
    )
    assert missing_delete.status_code == 404


def test_sql_injection_in_title_and_path_id(client: TestClient) -> None:
    sqli_title = "Matrix'; DROP TABLE movies; --"
    created = client.post("/api/movies", json={"title": sqli_title, "rating": 90})
    assert created.status_code == 201
    assert created.json()["movie"]["title"] == sqli_title

    listed = client.get("/api/movies")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["movies"][0]["title"] == sqli_title

    bad_ids = [
        "1 OR 1=1",
        "0",
        "-5",
        "abc",
        "99999999999999999999999",
    ]
    for bad_id in bad_ids:
        patch_resp = client.patch(f"/api/movies/{bad_id}", json={"rating": 50})
        assert patch_resp.status_code == 422
        _assert_security_headers(patch_resp)

        put_resp = client.put(f"/api/movies/{bad_id}", json={"rating": 50})
        assert put_resp.status_code == 422
        _assert_security_headers(put_resp)

        del_resp = client.delete(
            f"/api/movies/{bad_id}",
            headers={"Content-Type": "application/json"},
        )
        assert del_resp.status_code == 422
        _assert_security_headers(del_resp)


def test_xss_payload_stored_safely_and_frontend_has_no_unsafe_dom_sinks(
    client: TestClient,
) -> None:
    xss_title = "<script>alert('xss')</script><img src=x onerror=alert(1)>"
    resp = client.post("/api/movies", json={"title": xss_title, "rating": 75.5})
    assert resp.status_code == 201
    assert resp.json()["movie"]["title"] == xss_title

    app_js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    for forbidden in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
    ):
        assert forbidden not in app_js

    index_html = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    assert re.search(r"<script(?![^>]*\bsrc=)[^>]*>", index_html, re.IGNORECASE) is None
    assert "<style" not in index_html.lower()
    assert re.search(r"\son[a-z]+\s*=", index_html, re.IGNORECASE) is None


@pytest.mark.parametrize(
    "payload",
    [
        {"title": "", "rating": 50},
        {"title": "   ", "rating": 50},
        {"title": "A" * 121, "rating": 50},
        {"title": "Filme\x00Teste", "rating": 50},
        {"title": "Filme\nTeste", "rating": 50},
        {"title": "Filme\rTeste", "rating": 50},
        {"title": "Filme\tTeste", "rating": 50},
        {"title": "Filme\u202eTeste", "rating": 50},
        {"title": 123, "rating": 50},
        {"title": True, "rating": 50},
        {"title": "Filme Valido", "rating": True},
        {"title": "Filme Valido", "rating": False},
        {"title": "Filme Valido", "rating": "85"},
        {"title": "Filme Valido", "rating": -0.1},
        {"title": "Filme Valido", "rating": 100.1},
        {"title": "Filme Valido", "rating": 85.55},
        {"title": "Filme Valido", "rating": 50, "id": 99},
        {"title": "Filme Valido", "rating": 50, "extra": "proibido"},
    ],
)
def test_strict_validation_and_extra_forbid_on_create(
    client: TestClient, payload: dict
) -> None:
    resp = client.post("/api/movies", json=payload)
    assert resp.status_code == 422
    _assert_security_headers(resp)


def test_strict_validation_on_raw_non_finite_json_and_patch_extra(
    client: TestClient,
) -> None:
    created = client.post("/api/movies", json={"title": "Interestelar", "rating": 90})
    movie_id = created.json()["movie"]["id"]

    for raw_body in (
        '{"title": "Teste", "rating": NaN}',
        '{"title": "Teste", "rating": Infinity}',
        '{"title": "Teste", "rating": -Infinity}',
    ):
        resp = client.post(
            "/api/movies",
            content=raw_body,
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 422
        _assert_security_headers(resp)

    extra_patch = client.patch(
        f"/api/movies/{movie_id}",
        json={"rating": 80, "title": "Hack"},
    )
    assert extra_patch.status_code == 422
    _assert_security_headers(extra_patch)


def test_malformed_json_wrong_content_type_and_cross_origin_blocked(
    client: TestClient,
) -> None:
    created = client.post("/api/movies", json={"title": "Origem", "rating": 88})
    movie_id = created.json()["movie"]["id"]

    bad_json = client.post(
        "/api/movies",
        content="{invalid",
        headers={"Content-Type": "application/json"},
    )
    assert bad_json.status_code == 400
    assert "error" in bad_json.json()
    _assert_security_headers(bad_json)

    for method, url, body in (
        ("POST", "/api/movies", '{"title": "Teste", "rating": 80}'),
        ("PUT", f"/api/movies/{movie_id}", '{"rating": 80}'),
        ("PATCH", f"/api/movies/{movie_id}", '{"rating": 80}'),
        ("DELETE", f"/api/movies/{movie_id}", None),
    ):
        missing_ct = client.request(method, url, content=body)
        assert missing_ct.status_code == 400
        _assert_security_headers(missing_ct)

        wrong_ct = client.request(
            method,
            url,
            content=body,
            headers={"Content-Type": "text/plain"},
        )
        assert wrong_ct.status_code == 400
        _assert_security_headers(wrong_ct)

    bad_origin = client.post(
        "/api/movies",
        json={"title": "Teste", "rating": 80},
        headers={"Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403
    _assert_security_headers(bad_origin)

    bad_sec_fetch = client.post(
        "/api/movies",
        json={"title": "Teste", "rating": 80},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert bad_sec_fetch.status_code == 403
    _assert_security_headers(bad_sec_fetch)


def test_payload_size_limit_blocks_large_content_length_and_streamed_body(
    client: TestClient,
) -> None:
    oversized_json = '{"title": "' + ("A" * 11_000) + '", "rating": 50}'
    resp_cl = client.post(
        "/api/movies",
        content=oversized_json,
        headers={"Content-Type": "application/json"},
    )
    assert resp_cl.status_code == 413
    assert "error" in resp_cl.json()
    _assert_security_headers(resp_cl)

    def chunk_generator():
        yield b'{"title": "'
        for _ in range(12):
            yield b"B" * 1024
        yield b'", "rating": 50}'

    resp_stream = client.post(
        "/api/movies",
        content=chunk_generator(),
        headers={"Content-Type": "application/json"},
    )
    assert resp_stream.status_code == 413
    assert "error" in resp_stream.json()
    _assert_security_headers(resp_stream)


def test_rate_limiting_returns_429_with_retry_after_and_security_headers(
    tmp_path: Path,
) -> None:
    app = create_app(
        db_path=tmp_path / "rate.db",
        rate_limit_requests=3,
        rate_limit_window_seconds=60,
    )
    with TestClient(app) as rate_client:
        for _ in range(3):
            ok_resp = rate_client.get("/api/movies")
            assert ok_resp.status_code == 200

        blocked = rate_client.get("/api/movies")
        assert blocked.status_code == 429
        assert "retry-after" in blocked.headers
        assert "error" in blocked.json()
        _assert_security_headers(blocked)


def test_sqlite_internal_error_returns_clean_500_without_leaking_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(db_path=tmp_path / "err.db")

    def boom() -> list[dict]:
        raise sqlite3.OperationalError("no such table: secret_internal_path /var/db/movies.db")

    monkeypatch.setattr(app.state.repository, "list_movies", boom)

    with TestClient(app) as err_client:
        resp = err_client.get("/api/movies")
        assert resp.status_code == 500
        body = resp.json()
        assert body == {"error": "Erro interno do servidor. Tente novamente mais tarde."}
        raw_text = resp.text.lower()
        assert "sqlite" not in raw_text
        assert "traceback" not in raw_text
        assert "secret_internal_path" not in raw_text
        _assert_security_headers(resp)


def test_database_is_isolated_outside_static_directory(client: TestClient) -> None:
    assert DEFAULT_DB_PATH.is_absolute()
    assert DEFAULT_DB_PATH == DEFAULT_DB_PATH.resolve()
    assert not DEFAULT_DB_PATH.is_relative_to(STATIC_DIR.resolve())

    with pytest.raises(ValueError):
        MovieRepository(STATIC_DIR / "evil.db")

    with pytest.raises(ValueError):
        MovieRepository(STATIC_DIR / ".." / "static" / "evil.db")

    assert client.get("/static/movies.db").status_code == 404
    assert client.get("/data/movies.db").status_code == 404
    assert not any(STATIC_DIR.rglob("*.db"))
