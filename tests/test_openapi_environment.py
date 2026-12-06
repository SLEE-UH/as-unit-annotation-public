from fastapi import FastAPI

from app.main import _api_docs_options


def test_local_app_keeps_interactive_api_documentation(monkeypatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    app = FastAPI(**_api_docs_options())

    assert app.openapi_url == "/openapi.json"
    assert any(getattr(route, "path", None) == "/docs" for route in app.routes)
    assert any(getattr(route, "path", None) == "/redoc" for route in app.routes)


def test_production_app_disables_interactive_api_documentation(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    app = FastAPI(**_api_docs_options())

    assert app.openapi_url is None
    assert not any(
        getattr(route, "path", None) in {"/openapi.json", "/docs", "/redoc"}
        for route in app.routes
    )
