"""
行业模块SDK - 支持第三方开发行业模块

提供行业模块的标准接口定义、基类抽象、模块注册与动态加载机制。
第三方开发者可通过继承IndustryModuleBase实现自定义行业模块，
并通过SDK注册到平台中，实现行业能力的即插即用。

核心设计：
1. IndustryModuleBase: 行业模块基类，定义标准接口
2. ModuleRegistry: 模块注册表，管理模块的注册、发现、加载
3. ModuleLoader: 模块加载器，支持动态加载第三方模块包
4. ModuleContext: 模块运行上下文，提供平台服务访问能力
"""

import importlib
import inspect
import json
import os
import sys
import threading
import zipfile
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Type

from app.utils.logger import logger


class ModuleContext:
    """
    模块运行上下文 - 提供模块访问平台服务的能力

    通过上下文对象，模块可以：
    - 获取平台配置
    - 调用平台API
    - 访问知识库
    - 记录日志
    - 获取租户信息
    """

    def __init__(
        self,
        tenant_id: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
        api_key_id: Optional[str] = None,
    ):
        self._tenant_id = tenant_id
        self._config = config or {}
        self._api_key_id = api_key_id
        self._services: Dict[str, Any] = {}

    @property
    def tenant_id(self) -> Optional[str]:
        return self._tenant_id

    @property
    def api_key_id(self) -> Optional[str]:
        return self._api_key_id

    def get_config(self, key: str, default: Any = None) -> Any:
        """获取模块配置项"""
        return self._config.get(key, default)

    def set_config(self, key: str, value: Any) -> None:
        """设置模块配置项"""
        self._config[key] = value

    def register_service(self, name: str, service: Any) -> None:
        """注册服务到上下文"""
        self._services[name] = service

    def get_service(self, name: str) -> Optional[Any]:
        """获取上下文中的服务"""
        return self._services.get(name)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tenant_id": self._tenant_id,
            "api_key_id": self._api_key_id,
            "config_keys": list(self._config.keys()),
        }


class IndustryModuleBase(ABC):
    """
    行业模块基类 - 所有行业模块必须继承此基类

    第三方开发者需要：
    1. 继承IndustryModuleBase
    2. 实现所有抽象方法
    3. 在模块包的__init__.py中导出模块类

    模块包结构要求：
        my_industry_module/
        ├── __init__.py          # 导出模块类
        ├── manifest.json        # 模块元数据
        ├── ontology.py          # 行业本体定义（可选）
        ├── engine.py            # 核心处理引擎
        └── config_schema.json   # 配置项定义（可选）

    manifest.json格式：
        {
            "name": "my_industry_module",
            "display_name": "我的行业模块",
            "version": "1.0.0",
            "author": "作者名",
            "description": "模块描述",
            "category": "industry",
            "industry": "custom",
            "entry_module": "my_industry_module:MyIndustryModule",
            "permissions": ["document:read", "knowledge_base:read"],
            "min_platform_version": "2.0.0",
            "config_schema": {}
        }
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """模块唯一标识名"""
        pass

    @property
    @abstractmethod
    def display_name(self) -> str:
        """模块展示名称"""
        pass

    @property
    @abstractmethod
    def version(self) -> str:
        """模块版本号"""
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        """模块描述"""
        pass

    @property
    def category(self) -> str:
        """模块类别（industry/utility/integration）"""
        return "industry"

    @property
    def industry(self) -> str:
        """行业标识（financial/legal/government/medical/custom）"""
        return "custom"

    @property
    def permissions(self) -> List[str]:
        """模块所需权限列表"""
        return []

    @property
    def config_schema(self) -> Dict[str, Any]:
        """模块配置项Schema"""
        return {}

    @abstractmethod
    def initialize(self, context: ModuleContext) -> None:
        """
        模块初始化

        在模块加载时调用，用于初始化模块状态和依赖。

        Args:
            context: 模块运行上下文
        """
        pass

    @abstractmethod
    def process_document(self, text: str, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        处理文档文本

        行业模块的核心方法，对文档文本进行行业特定的处理。

        Args:
            text: 文档文本
            options: 处理选项

        Returns:
            处理结果字典，至少包含status和data字段
        """
        pass

    @abstractmethod
    def get_capabilities(self) -> List[Dict[str, Any]]:
        """
        获取模块能力列表

        返回模块提供的所有能力描述，供平台展示和路由。

        Returns:
            能力列表，每项包含name/description/input/output字段
        """
        pass

    def health_check(self) -> Dict[str, Any]:
        """
        模块健康检查

        检查模块是否正常运行，可被子类覆盖实现自定义检查逻辑。

        Returns:
            健康状态字典
        """
        return {
            "status": "healthy",
            "module": self.name,
            "version": self.version,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def shutdown(self) -> None:
        """
        模块关闭

        在模块卸载时调用，用于释放资源。可被子类覆盖。
        """
        pass

    def get_info(self) -> Dict[str, Any]:
        """获取模块完整信息"""
        return {
            "name": self.name,
            "display_name": self.display_name,
            "version": self.version,
            "description": self.description,
            "category": self.category,
            "industry": self.industry,
            "permissions": self.permissions,
            "config_schema": self.config_schema,
            "capabilities": self.get_capabilities(),
        }


class ModuleRegistry:
    """
    模块注册表 - 管理行业模块的注册、发现、生命周期

    核心职责：
    1. 模块注册与注销
    2. 模块发现与查询
    3. 模块实例管理
    4. 模块健康监控
    """

    def __init__(self):
        self._modules: Dict[str, IndustryModuleBase] = {}
        self._module_contexts: Dict[str, ModuleContext] = {}
        self._lock = threading.RLock()

    def register(
        self,
        module: IndustryModuleBase,
        context: Optional[ModuleContext] = None,
    ) -> bool:
        """
        注册行业模块

        Args:
            module: 模块实例
            context: 模块运行上下文

        Returns:
            是否注册成功
        """
        with self._lock:
            name = module.name
            if name in self._modules:
                logger.warning("Module already registered: %s, replacing", name)
                self._modules[name].shutdown()

            ctx = context or ModuleContext()
            try:
                module.initialize(ctx)
                self._modules[name] = module
                self._module_contexts[name] = ctx
                logger.info("Module registered: %s v%s", name, module.version)
                return True
            except Exception as e:
                logger.error("Module initialization failed: %s, error: %s", name, str(e))
                return False

    def unregister(self, name: str) -> bool:
        """
        注销行业模块

        Args:
            name: 模块名称

        Returns:
            是否注销成功
        """
        with self._lock:
            module = self._modules.pop(name, None)
            self._module_contexts.pop(name, None)
            if module:
                try:
                    module.shutdown()
                except Exception as e:
                    logger.error("Module shutdown error: %s, error: %s", name, str(e))
                logger.info("Module unregistered: %s", name)
                return True
            return False

    def get_module(self, name: str) -> Optional[IndustryModuleBase]:
        """获取已注册的模块实例"""
        return self._modules.get(name)

    def get_all_modules(self) -> Dict[str, IndustryModuleBase]:
        """获取所有已注册模块"""
        return dict(self._modules)

    def get_modules_by_category(self, category: str) -> List[IndustryModuleBase]:
        """按类别获取模块"""
        return [m for m in self._modules.values() if m.category == category]

    def get_modules_by_industry(self, industry: str) -> List[IndustryModuleBase]:
        """按行业获取模块"""
        return [m for m in self._modules.values() if m.industry == industry]

    def get_module_info(self, name: str) -> Optional[Dict[str, Any]]:
        """获取模块信息"""
        module = self._modules.get(name)
        if module:
            return module.get_info()
        return None

    def get_all_module_info(self) -> List[Dict[str, Any]]:
        """获取所有模块信息"""
        return [m.get_info() for m in self._modules.values()]

    def process_with_module(
        self,
        name: str,
        text: str,
        options: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        使用指定模块处理文档

        Args:
            name: 模块名称
            text: 文档文本
            options: 处理选项

        Returns:
            处理结果，模块不存在返回None
        """
        module = self._modules.get(name)
        if not module:
            logger.warning("Module not found: %s", name)
            return None
        try:
            return module.process_document(text, options)
        except Exception as e:
            logger.error("Module process error: %s, error: %s", name, str(e))
            return {
                "status": "error",
                "error": str(e),
                "module": name,
            }

    def health_check_all(self) -> Dict[str, Dict[str, Any]]:
        """对所有模块进行健康检查"""
        results = {}
        for name, module in self._modules.items():
            try:
                results[name] = module.health_check()
            except Exception as e:
                results[name] = {
                    "status": "unhealthy",
                    "module": name,
                    "error": str(e),
                }
        return results


class ModuleLoader:
    """
    模块加载器 - 动态加载第三方行业模块包

    支持两种加载方式：
    1. Python包加载：从已安装的Python包中加载模块
    2. ZIP包加载：从ZIP格式的模块包中加载模块

    模块包格式要求：
    - 必须包含manifest.json元数据文件
    - 必须包含entry_module指定的模块类
    - 模块类必须继承IndustryModuleBase
    """

    def __init__(self, registry: ModuleRegistry, plugin_dir: Optional[str] = None):
        self._registry = registry
        self._plugin_dir = plugin_dir or os.path.join(
            os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")),
            "data", "plugins",
        )
        os.makedirs(self._plugin_dir, exist_ok=True)

    def load_from_package(self, package_name: str, entry_class: str) -> Optional[IndustryModuleBase]:
        """
        从已安装的Python包加载模块

        Args:
            package_name: Python包名
            entry_class: 模块类名（格式：module_path:ClassName）

        Returns:
            加载的模块实例，失败返回None
        """
        try:
            module_path, class_name = entry_class.split(":")
            full_module_path = f"{package_name}.{module_path}" if "." not in module_path else module_path

            module = importlib.import_module(full_module_path)
            cls = getattr(module, class_name)

            if not inspect.isclass(cls) or not issubclass(cls, IndustryModuleBase):
                logger.error("Entry class does not extend IndustryModuleBase: %s", entry_class)
                return None

            instance = cls()
            logger.info("Loaded module from package: %s:%s", package_name, entry_class)
            return instance
        except Exception as e:
            logger.error("Failed to load module from package %s: %s", package_name, str(e))
            return None

    def load_from_zip(self, zip_path: str) -> Optional[IndustryModuleBase]:
        """
        从ZIP包加载模块

        ZIP包结构：
        - manifest.json: 模块元数据
        - Python模块文件

        Args:
            zip_path: ZIP文件路径

        Returns:
            加载的模块实例，失败返回None
        """
        try:
            if not os.path.exists(zip_path):
                logger.error("ZIP file not found: %s", zip_path)
                return None

            extract_dir = os.path.join(self._plugin_dir, os.path.splitext(os.path.basename(zip_path))[0])
            os.makedirs(extract_dir, exist_ok=True)

            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

            manifest = self._load_manifest(extract_dir)
            if not manifest:
                return None

            if extract_dir not in sys.path:
                sys.path.insert(0, extract_dir)

            entry_module = manifest.get("entry_module", "")
            instance = self._instantiate_module(entry_module)
            if instance:
                logger.info("Loaded module from ZIP: %s v%s", manifest.get("name"), manifest.get("version"))
            return instance
        except Exception as e:
            logger.error("Failed to load module from ZIP %s: %s", zip_path, str(e))
            return None

    def load_from_directory(self, dir_path: str) -> Optional[IndustryModuleBase]:
        """
        从目录加载模块

        Args:
            dir_path: 模块目录路径

        Returns:
            加载的模块实例，失败返回None
        """
        try:
            if not os.path.isdir(dir_path):
                logger.error("Directory not found: %s", dir_path)
                return None

            manifest = self._load_manifest(dir_path)
            if not manifest:
                return None

            if dir_path not in sys.path:
                sys.path.insert(0, dir_path)

            entry_module = manifest.get("entry_module", "")
            instance = self._instantiate_module(entry_module)
            if instance:
                logger.info("Loaded module from directory: %s v%s", manifest.get("name"), manifest.get("version"))
            return instance
        except Exception as e:
            logger.error("Failed to load module from directory %s: %s", dir_path, str(e))
            return None

    def load_and_register(
        self,
        source: str,
        source_type: str = "package",
        context: Optional[ModuleContext] = None,
    ) -> Optional[str]:
        """
        加载并注册模块

        Args:
            source: 加载源（包名/ZIP路径/目录路径）
            source_type: 加载类型（package/zip/directory）
            context: 模块运行上下文

        Returns:
            注册的模块名称，失败返回None
        """
        module = None
        if source_type == "package":
            manifest = self._load_manifest_from_package(source)
            entry_class = manifest.get("entry_module", "") if manifest else source
            module = self.load_from_package(source, entry_class)
        elif source_type == "zip":
            module = self.load_from_zip(source)
        elif source_type == "directory":
            module = self.load_from_directory(source)

        if module:
            if self._registry.register(module, context):
                return module.name
        return None

    def _load_manifest(self, dir_path: str) -> Optional[Dict[str, Any]]:
        """从目录加载manifest.json"""
        manifest_path = os.path.join(dir_path, "manifest.json")
        if not os.path.exists(manifest_path):
            logger.error("manifest.json not found in: %s", dir_path)
            return None
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError) as e:
            logger.error("Failed to load manifest.json: %s", str(e))
            return None

    def _load_manifest_from_package(self, package_name: str) -> Optional[Dict[str, Any]]:
        """从已安装的Python包加载manifest.json"""
        try:
            pkg = importlib.import_module(package_name)
            pkg_dir = os.path.dirname(pkg.__file__)
            return self._load_manifest(pkg_dir)
        except ImportError as e:
            logger.error("Package not found: %s, error: %s", package_name, str(e))
            return None

    def _instantiate_module(self, entry_module: str) -> Optional[IndustryModuleBase]:
        """根据entry_module字符串实例化模块类"""
        try:
            if ":" not in entry_module:
                logger.error("Invalid entry_module format: %s (expected module_path:ClassName)", entry_module)
                return None

            module_path, class_name = entry_module.split(":", 1)
            module = importlib.import_module(module_path)
            cls = getattr(module, class_name)

            if not inspect.isclass(cls) or not issubclass(cls, IndustryModuleBase):
                logger.error("Entry class does not extend IndustryModuleBase: %s", entry_module)
                return None

            return cls()
        except Exception as e:
            logger.error("Failed to instantiate module %s: %s", entry_module, str(e))
            return None


# 全局模块注册表实例
_global_registry = ModuleRegistry()
_global_loader = None


def get_module_registry() -> ModuleRegistry:
    """获取全局模块注册表"""
    return _global_registry


def get_module_loader() -> ModuleLoader:
    """获取全局模块加载器"""
    global _global_loader
    if _global_loader is None:
        _global_loader = ModuleLoader(_global_registry)
    return _global_loader
