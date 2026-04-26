import logging
import os
import sys
from logging.handlers import RotatingFileHandler


def setup_logger(name: str, level: str = "INFO", log_dir: str = "data/logs") -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    if logger.handlers:
        return logger

    try:
        from app.security.sensitive_filter import SensitiveLogFilter
        sensitive_filter = SensitiveLogFilter()
        logger.addFilter(sensitive_filter)
    except ImportError:
        sensitive_filter = None

    formatter = logging.Formatter(
        "[%(asctime)s] %(levelname)s in %(module)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    if sensitive_filter:
        console_handler.addFilter(sensitive_filter)
    logger.addHandler(console_handler)

    try:
        os.makedirs(log_dir, exist_ok=True)
        file_handler = RotatingFileHandler(
            os.path.join(log_dir, f"{name}.log"),
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
        )
        file_handler.setFormatter(formatter)
        if sensitive_filter:
            file_handler.addFilter(sensitive_filter)
        logger.addHandler(file_handler)
    except OSError:
        pass

    return logger


logger = setup_logger("app")
