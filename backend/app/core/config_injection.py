"""
配置注入 - 从环境变量/配置文件注入配置到DI容器

功能：
1. 从环境变量加载配置
2. 从YAML文件加载配置
3. 配置验证
4. 配置合并（环境变量 > 配置文件 > 默认值）
5. 配置注入到DI容器
"""

import os
from typing import Any, Dict, Optional

from app.utils.logger import logger


class ConfigInjector:
    """配置注入器"""

    def __init__(self):
        self._config: Dict[str, Any] = {}

    def load_from_env(self, prefix: str = "IDA_") -> Dict[str, Any]:
        """从环境变量加载配置"""
        config = {}

        for key, value in os.environ.items():
            if key.startswith(prefix):
                config_key = key[len(prefix):]
                config[config_key] = value

        self._config.update(config)
        return config

    def load_from_yaml(self, filepath: str) -> Dict[str, Any]:
        """从YAML文件加载配置"""
        try:
            import yaml
            with open(filepath, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}

            self._config.update(data)
            return data
        except FileNotFoundError:
            logger.warning("Config file not found: %s", filepath)
            return {}
        except Exception as e:
            logger.warning("Failed to load config from %s: %s", filepath, str(e))
            return {}

    def get(self, key: str, default: Any = None) -> Any:
        """获取配置值"""
        return self._config.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """设置配置值"""
        self._config[key] = value

    def validate(self, required_keys: list) -> bool:
        """验证配置完整性"""
        missing = [key for key in required_keys if key not in self._config]
        if missing:
            logger.warning("Missing required config keys: %s", missing)
            return False
        return True

    def merge_configs(
        self,
        defaults: Dict[str, Any],
        file_config: Dict[str, Any],
        env_prefix: str = "IDA_",
    ) -> Dict[str, Any]:
        """合并配置：环境变量 > 配置文件 > 默认值"""
        merged = dict(defaults)
        merged.update(file_config)

        for key, value in os.environ.items():
            if key.startswith(env_prefix):
                config_key = key[len(env_prefix):].lower()
                merged[config_key] = value

        self._config.update(merged)
        return merged

    def inject_to_container(self, container: Any) -> None:
        """将配置注入到DI容器"""
        try:
            from app.core.di_container import ServiceLifetime
            container.register_factory(
                dict,
                lambda: dict(self._config),
                lifetime=ServiceLifetime.SINGLETON,
            )
        except Exception as e:
            logger.warning("Failed to inject config to container: %s", str(e))


class ConfigInjection:
    """配置注入（兼容旧接口）"""

    def __init__(self, config_prefix: str = "IDA"):
        self._prefix = config_prefix
        self._config: Dict[str, Any] = {}

    def load_from_env(self) -> Dict[str, Any]:
        """从环境变量加载配置"""
        config = {}
        prefix = f"{self._prefix}_"

        for key, value in os.environ.items():
            if key.startswith(prefix):
                config_key = key[len(prefix):].lower()
                config[config_key] = value

        self._config.update(config)
        return config

    def load_from_yaml(self, filepath: str) -> Dict[str, Any]:
        """从YAML文件加载配置"""
        try:
            import yaml
            with open(filepath, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}

            self._config.update(data)
            return data
        except FileNotFoundError:
            logger.warning("Config file not found: %s", filepath)
            return {}
        except Exception as e:
            logger.warning("Failed to load config from %s: %s", filepath, str(e))
            return {}

    def get(self, key: str, default: Any = None) -> Any:
        """获取配置值"""
        return self._config.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """设置配置值"""
        self._config[key] = value

    def validate(self, required_keys: list) -> bool:
        """验证配置完整性"""
        missing = [key for key in required_keys if key not in self._config]
        if missing:
            logger.warning("Missing required config keys: %s", missing)
            return False
        return True

    def inject_to_container(self, container: Any) -> None:
        """将配置注入到DI容器"""
        try:
            from app.core.di_container import ServiceLifetime
            container.register_factory(
                dict,
                lambda: dict(self._config),
                lifetime=ServiceLifetime.SINGLETON,
            )
        except Exception as e:
            logger.warning("Failed to inject config to container: %s", str(e))
