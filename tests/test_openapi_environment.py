from importlib import reload

import app.main as app_main


def test_local_app_keeps_interactive_api_documentation(monkeypatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    app = reload(app_main).app

    assert app.openapi_url == "/openapi.json"
    assert any(getattr(route, "path", None) == "/docs" for route in app.routes)
    assert any(getattr(route, "path", None) == "/redoc" for route in app.routes)


def test_production_app_disables_interactive_api_documentation(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    app = reload(app_main).app

    assert app.openapi_url is None
    assert not any(
        getattr(route, "path", None) in {"/openapi.json", "/docs", "/redoc"}
        for route in app.routes
    )
