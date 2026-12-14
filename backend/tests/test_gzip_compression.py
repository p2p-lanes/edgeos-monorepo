"""The API compresses responses with GZipMiddleware.

Large, repetitive JSON/ICS payloads (e.g. a popup's ~310 KB public calendar
feed) dominated page-load time on slow connections. Compression itself is
Starlette's; this pins that the real application wires it in, nested inside
RequestContextMiddleware.
"""

from starlette.middleware.gzip import GZipMiddleware


def test_real_app_wires_gzip_inside_request_context() -> None:
    from app.core.logging import RequestContextMiddleware
    from app.main import application

    classes = [m.cls for m in application.user_middleware]
    assert GZipMiddleware in classes, "GZipMiddleware not registered"
    # Starlette inserts each add_middleware() at index 0, so user_middleware[0]
    # is the outermost. RequestContextMiddleware must stay outermost (it logs
    # every request), with GZip nested inside it.
    assert classes[0] is RequestContextMiddleware
    assert classes.index(GZipMiddleware) > classes.index(RequestContextMiddleware)
