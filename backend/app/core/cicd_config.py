"""
CI/CD配置 - 覆盖率门禁/安全扫描/多环境配置
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class CoverageConfig:
    """覆盖率配置"""
    min_coverage: int = 60
    report_format: str = "xml"
    fail_under: int = 60
    exclude_paths: List[str] = field(default_factory=lambda: ["tests/*", "migrations/*"])


@dataclass
class SecurityScanConfig:
    """安全扫描配置"""
    bandit_severity_threshold: str = "medium"
    bandit_confidence_threshold: str = "medium"
    trivy_severity_levels: List[str] = field(default_factory=lambda: ["CRITICAL", "HIGH"])
    trivy_ignore_file: str = ".trivyignore"
    safety_db_url: str = ""


@dataclass
class EnvironmentConfig:
    """环境配置"""
    name: str = "development"
    replicas: int = 1
    cpu: str = "500m"
    memory: str = "512Mi"
    log_level: str = "DEBUG"
    encryption_enabled: bool = False
    debug: bool = True

    @classmethod
    def dev(cls) -> "EnvironmentConfig":
        return cls(
            name="development",
            replicas=1,
            cpu="500m",
            memory="512Mi",
            log_level="DEBUG",
            encryption_enabled=False,
            debug=True,
        )

    @classmethod
    def staging(cls) -> "EnvironmentConfig":
        return cls(
            name="staging",
            replicas=2,
            cpu="1000m",
            memory="1Gi",
            log_level="INFO",
            encryption_enabled=True,
            debug=False,
        )

    @classmethod
    def prod(cls) -> "EnvironmentConfig":
        return cls(
            name="production",
            replicas=3,
            cpu="2000m",
            memory="2Gi",
            log_level="WARNING",
            encryption_enabled=True,
            debug=False,
        )
