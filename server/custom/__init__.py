"""HamStash Fork custom extensions package."""
from fastapi import FastAPI


def register_custom_routers(app: FastAPI) -> None:
    # Lazy imports avoid circular init when upstream modules import custom.config/custom.sources.
    from custom.routers import (
        custom_settings,
        danmaku,
        dashboard,
        library_custom,
        multi_search,
        themes_download,
    )

    app.include_router(custom_settings.router)
    app.include_router(dashboard.router)
    app.include_router(library_custom.router)
    app.include_router(multi_search.router)
    app.include_router(danmaku.router)
    app.include_router(themes_download.router)
