from app.middleware.middleware import (
    RequestLoggingMiddleware,
    ExceptionHandlerMiddleware,
    SecurityHeadersMiddleware,
)


def register_middleware(app):
    RequestLoggingMiddleware(app)
    ExceptionHandlerMiddleware(app)
    SecurityHeadersMiddleware(app)
