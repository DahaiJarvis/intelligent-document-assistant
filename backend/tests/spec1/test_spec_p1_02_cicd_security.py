"""
SPEC-P1-02: CI/CD完善与安全扫描 - TDD测试

测试目标:
1. 覆盖率门禁配置
2. 安全扫描工具集成
3. 多环境配置
4. 前端测试配置

注: CI/CD相关测试主要是配置验证，而非运行时测试

TDD阶段: Red
"""

import os
import yaml
import pytest
from pathlib import Path


# ============================================================
# 1. 覆盖率门禁配置测试
# ============================================================

class TestCoverageGate:
    """测试覆盖率门禁配置"""

    def test_pytest_ini_has_coverage_config(self):
        """pytest.ini应包含覆盖率配置"""
        pytest_ini_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "pytest.ini"
        )
        if os.path.exists(pytest_ini_path):
            with open(pytest_ini_path, "r") as f:
                content = f.read()
            assert "cov" in content.lower() or "coverage" in content.lower()

    def test_coverage_threshold_configurable(self):
        """覆盖率阈值应可配置"""
        from app.core.cicd_config import CoverageConfig

        config = CoverageConfig(min_coverage=60)
        assert config.min_coverage == 60

    def test_coverage_threshold_default(self):
        """覆盖率阈值应有默认值"""
        from app.core.cicd_config import CoverageConfig

        config = CoverageConfig()
        assert config.min_coverage >= 60

    def test_coverage_report_format(self):
        """覆盖率报告应支持xml格式"""
        from app.core.cicd_config import CoverageConfig

        config = CoverageConfig(report_format="xml")
        assert config.report_format == "xml"


# ============================================================
# 2. CI Pipeline配置测试
# ============================================================

class TestCIPipelineConfig:
    """测试CI Pipeline配置"""

    def test_ci_yml_exists(self):
        """CI配置文件应存在"""
        ci_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            ".github", "workflows", "ci.yml"
        )
        assert os.path.exists(ci_path), f"CI配置文件不存在: {ci_path}"

    def test_ci_yml_has_lint_stage(self):
        """CI应包含Lint阶段"""
        ci_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            ".github", "workflows", "ci.yml"
        )
        if os.path.exists(ci_path):
            with open(ci_path, "r") as f:
                content = yaml.safe_load(f)
            jobs = content.get("jobs", {})
            assert any("lint" in job_name.lower() for job_name in jobs.keys())

    def test_ci_yml_has_test_stage(self):
        """CI应包含Test阶段"""
        ci_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            ".github", "workflows", "ci.yml"
        )
        if os.path.exists(ci_path):
            with open(ci_path, "r") as f:
                content = yaml.safe_load(f)
            jobs = content.get("jobs", {})
            assert any("test" in job_name.lower() for job_name in jobs.keys())

    def test_ci_yml_has_security_scan_stage(self):
        """CI应包含安全扫描阶段"""
        ci_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            ".github", "workflows", "ci.yml"
        )
        if os.path.exists(ci_path):
            with open(ci_path, "r") as f:
                content = yaml.safe_load(f)
            jobs = content.get("jobs", {})
            has_security = any(
                "security" in job_name.lower() or "scan" in job_name.lower()
                for job_name in jobs.keys()
            )
            assert has_security, "CI缺少安全扫描阶段"

    def test_ci_yml_has_build_stage(self):
        """CI应包含Build阶段"""
        ci_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            ".github", "workflows", "ci.yml"
        )
        if os.path.exists(ci_path):
            with open(ci_path, "r") as f:
                content = yaml.safe_load(f)
            jobs = content.get("jobs", {})
            assert any("build" in job_name.lower() for job_name in jobs.keys())


# ============================================================
# 3. 安全扫描配置测试
# ============================================================

class TestSecurityScanningConfig:
    """测试安全扫描配置"""

    def test_bandit_config_exists(self):
        """应存在Bandit配置"""
        from app.core.cicd_config import SecurityScanConfig

        config = SecurityScanConfig()
        assert hasattr(config, "bandit_severity_threshold")

    def test_trivy_config_exists(self):
        """应存在Trivy配置"""
        from app.core.cicd_config import SecurityScanConfig

        config = SecurityScanConfig()
        assert hasattr(config, "trivy_severity_levels")

    def test_security_scan_blocks_on_high_severity(self):
        """HIGH级别安全问题应阻止构建"""
        from app.core.cicd_config import SecurityScanConfig

        config = SecurityScanConfig()
        assert "HIGH" in config.trivy_severity_levels or "CRITICAL" in config.trivy_severity_levels

    def test_trivyignore_file_format(self, tmp_path):
        """Trivy忽略文件格式应正确"""
        trivyignore = tmp_path / ".trivyignore"
        trivyignore.write_text("# CVE-2024-0001 - 已评估，暂不修复\nCVE-2024-0001\n")

        content = trivyignore.read_text()
        lines = [l.strip() for l in content.strip().split("\n") if l.strip() and not l.startswith("#")]
        for line in lines:
            assert line.startswith("CVE-") or line.startswith("GHSA-")


# ============================================================
# 4. 多环境配置测试
# ============================================================

class TestMultiEnvironmentConfig:
    """测试多环境配置"""

    def test_environment_config_structure(self):
        """环境配置应有标准结构"""
        from app.core.cicd_config import EnvironmentConfig

        config = EnvironmentConfig(
            name="staging",
            replicas=2,
            cpu="1000m",
            memory="1Gi",
            log_level="INFO",
        )
        assert config.name == "staging"
        assert config.replicas == 2

    def test_dev_environment_defaults(self):
        """开发环境应有合理默认值"""
        from app.core.cicd_config import EnvironmentConfig

        config = EnvironmentConfig.dev()
        assert config.replicas == 1
        assert config.log_level == "DEBUG"

    def test_staging_environment_defaults(self):
        """预发环境应有合理默认值"""
        from app.core.cicd_config import EnvironmentConfig

        config = EnvironmentConfig.staging()
        assert config.replicas >= 2
        assert config.log_level == "INFO"

    def test_prod_environment_defaults(self):
        """生产环境应有合理默认值"""
        from app.core.cicd_config import EnvironmentConfig

        config = EnvironmentConfig.prod()
        assert config.replicas >= 3
        assert config.log_level == "WARNING"
        assert config.encryption_enabled is True

    def test_environment_isolation(self):
        """不同环境配置应隔离"""
        from app.core.cicd_config import EnvironmentConfig

        dev = EnvironmentConfig.dev()
        prod = EnvironmentConfig.prod()

        assert dev.replicas != prod.replicas
        assert dev.log_level != prod.log_level


# ============================================================
# 5. 前端测试配置测试
# ============================================================

class TestFrontendTestConfig:
    """测试前端测试配置"""

    def test_vitest_config_exists(self):
        """应存在Vitest配置"""
        frontend_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "frontend"
        )
        vitest_path = os.path.join(frontend_dir, "vitest.config.ts")
        if os.path.exists(frontend_dir):
            assert os.path.exists(vitest_path), "前端缺少vitest.config.ts"

    def test_playwright_config_exists(self):
        """应存在Playwright配置"""
        frontend_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "frontend"
        )
        playwright_path = os.path.join(frontend_dir, "playwright.config.ts")
        if os.path.exists(frontend_dir):
            assert os.path.exists(playwright_path), "前端缺少playwright.config.ts"

    def test_frontend_test_directory_exists(self):
        """前端测试目录应存在"""
        frontend_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "frontend"
        )
        if os.path.exists(frontend_dir):
            test_dir = os.path.join(frontend_dir, "src", "tests")
            assert os.path.exists(test_dir), "前端缺少测试目录"
