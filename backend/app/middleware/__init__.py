from app.middleware.middleware import (
    RequestLoggingMiddleware,
    ExceptionHandlerMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.metrics import MetricsMiddleware


def register_middleware(app):
    RequestLoggingMiddleware(app)
    ExceptionHandlerMiddleware(app)
    SecurityHeadersMiddleware(app)
    MetricsMiddleware(app)
