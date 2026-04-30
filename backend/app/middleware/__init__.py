from app.middleware.middleware import (
    RequestLoggingMiddleware,
    ExceptionHandlerMiddleware,
    SecurityHeadersMiddleware,
    TracingMiddleware,
)
from app.core.metrics import MetricsMiddleware


def register_middleware(app):
    TracingMiddleware(app)
    RequestLoggingMiddleware(app)
    ExceptionHandlerMiddleware(app)
    SecurityHeadersMiddleware(app)
    MetricsMiddleware(app)
