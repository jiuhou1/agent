"""
╔══════════════════════════════════════════════════════════════════╗
║  ConfigValidator / DataFaker / ScenarioContext                  ║
║  配置校验器 · 动态数据生成器 · 场景上下文管理器                 ║
╚══════════════════════════════════════════════════════════════════╝

本文件包含三个独立功能模块：

  1. ConfigValidator  — 校验用户提供的 YAML 配置文件是否符合预期 schema
                       （accounts/urls/settings 分别校验）

  2. DataFaker        — 将测试用例中的占位符 {random_name}, {timestamp} 等
                       替换为真实生成的随机值，同一次运行中相同占位符值一致

  3. ScenarioContext  — 跨步骤数据依赖管理，例如步骤1创建的用户名供步骤2使用
"""

import re
import os
import random
import string
import time
import uuid as _uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field


# ════════════════════════════════════════════════════════════════════════════════
# 1. 配置校验器 — ConfigValidator
# ════════════════════════════════════════════════════════════════════════════════

@dataclass
class ValidationResult:
    """
    校验结果的数据模型。

    Attributes:
        is_valid: 是否通过校验（errors 为空即为 True）
        errors:   错误列表（阻止生成的硬性错误）
        warnings: 警告列表（不影响生成，但建议用户关注）
    """
    is_valid: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class ConfigValidator:
    """
    配置校验器 — 检查用户提供的 YAML 配置文件的格式和必填字段。

    支持三种配置文件的校验：
      - accounts.yaml:  测试账号（用户名/密码）
      - urls.yaml:      页面 URL
      - settings.yaml:  运行设置（browser/timeout/headless 等）

    同时也支持校验页面快照 JSON 和测试用例 Markdown 的基本格式。

    使用示例:
        result = ConfigValidator.validate_settings(data)
        if not result.is_valid:
            for err in result.errors:
                print(f"配置错误: {err}")
    """

    # ── 必填/可选字段定义 ──────────────────────────────────────────────────

    # 账号配置中每个账号必须包含的字段
    REQUIRED_ACCOUNT_FIELDS = ["username", "password"]
    # 账号配置中可选的扩展字段
    OPTIONAL_ACCOUNT_FIELDS = ["domain", "remark", "env"]

    # URL 配置中必须存在的字段
    REQUIRED_URL_FIELDS = ["login_url", "base_url"]
    # URL 配置中可选的字段
    OPTIONAL_URL_FIELDS = ["api_base"]

    # 运行设置中必须存在的字段
    REQUIRED_SETTINGS_FIELDS = ["browser", "timeout", "headless"]
    # 运行设置中可选的字段
    OPTIONAL_SETTINGS_FIELDS = ["viewport", "retry_times", "locale"]

    # 支持的浏览器列表
    VALID_BROWSERS = ["chromium", "firefox", "webkit"]

    # ── 校验方法 ────────────────────────────────────────────────────────────

    @classmethod
    def validate_accounts(cls, data: Any) -> ValidationResult:
        """
        校验 accounts.yaml 的结构。

        要求：
          - 数据必须是 dict 类型（YAML 对象）
          - 每个账号必须包含 username 和 password 字段
          - username 和 password 必须是字符串

        参数:
            data: 从 YAML 解析出的账号数据

        返回:
            ValidationResult — 包含校验结果和错误/警告信息
        """
        result = ValidationResult()
        # 检查数据类型
        if not isinstance(data, dict):
            result.is_valid = False
            result.errors.append("accounts.yaml 必须是 YAML 对象（dict）")
            return result

        # 逐账号校验
        for key, value in data.items():
            if not isinstance(value, dict):
                result.errors.append(f"账号 '{key}' 的值必须是对象")
                continue
            # 检查必填字段
            for field in cls.REQUIRED_ACCOUNT_FIELDS:
                if field not in value:
                    result.errors.append(f"账号 '{key}' 缺少必填字段: {field}")
            # 检查字段类型
            if "username" in value and not isinstance(value["username"], str):
                result.errors.append(f"账号 '{key}'.username 必须是字符串")
            if "password" in value and not isinstance(value["password"], str):
                result.errors.append(f"账号 '{key}'.password 必须是字符串")

        # 无错误则标记为通过
        if not result.errors:
            result.is_valid = True
        return result

    @classmethod
    def validate_urls(cls, data: Any) -> ValidationResult:
        """
        校验 urls.yaml 的结构。

        要求：
          - 数据必须是 dict 类型
          - 必须包含 login_url 和 base_url 字段
          - URL 必须以 http:// 或 https:// 开头

        参数:
            data: 从 YAML 解析出的 URL 数据

        返回:
            ValidationResult
        """
        result = ValidationResult()
        if not isinstance(data, dict):
            result.is_valid = False
            result.errors.append("urls.yaml 必须是 YAML 对象")
            return result

        # 检查必填字段
        for field in cls.REQUIRED_URL_FIELDS:
            if field not in data:
                result.errors.append(f"urls.yaml 缺少必填字段: {field}")
            elif not isinstance(data[field], str):
                result.errors.append(f"urls.yaml.{field} 必须是字符串")
            elif not data[field].startswith(("http://", "https://")):
                result.warnings.append(f"urls.yaml.{field} 不是有效的 HTTP URL: {data[field]}")
        return result

    @classmethod
    def validate_settings(cls, data: Any) -> ValidationResult:
        """
        校验 settings.yaml 的结构。

        要求：
          - 数据必须是 dict 类型
          - 必须包含 browser, timeout, headless 字段
          - browser 必须是 chromium/firefox/webkit 之一
          - timeout 必须是正整数
          - headless 建议使用布尔值

        参数:
            data: 从 YAML 解析出的设置数据

        返回:
            ValidationResult
        """
        result = ValidationResult()
        if not isinstance(data, dict):
            result.is_valid = False
            result.errors.append("settings.yaml 必须是 YAML 对象")
            return result

        # 检查必填字段是否存在
        for field in cls.REQUIRED_SETTINGS_FIELDS:
            if field not in data:
                result.errors.append(f"settings.yaml 缺少必填字段: {field}")

        # 检查浏览器取值
        if "browser" in data and data["browser"] not in cls.VALID_BROWSERS:
            result.errors.append(
                f"settings.yaml.browser 必须是 {cls.VALID_BROWSERS} 之一，"
                f"当前为: {data['browser']}"
            )

        # 检查超时时间的合理性
        if "timeout" in data and (not isinstance(data["timeout"], (int, float)) or data["timeout"] <= 0):
            result.errors.append("settings.yaml.timeout 必须是正整数（秒）")

        # 检查 headless 类型
        if "headless" in data and not isinstance(data["headless"], bool):
            result.warnings.append("settings.yaml.headless 建议使用布尔值")

        return result

    @classmethod
    def validate_page_snapshot(cls, data: Any) -> ValidationResult:
        """
        校验页面快照 JSON 的基本结构。

        要求：
          - 数据必须是 dict 类型
          - 必须包含 refs 字段
          - refs 中的每个条目建议包含 role 字段

        参数:
            data: 页面快照 JSON 数据

        返回:
            ValidationResult
        """
        result = ValidationResult()
        if not isinstance(data, dict):
            result.is_valid = False
            result.errors.append("页面快照必须是 JSON 对象（dict）")
            return result

        # 检查 refs 是否存在
        refs = data.get("refs")
        if not refs:
            result.errors.append("页面快照缺少 'refs' 字段")
            return result

        if not isinstance(refs, dict):
            result.errors.append("refs 必须是对象 (dict)")
            return result

        # 逐个检查 ref 条目
        for ref_id, info in refs.items():
            if not isinstance(info, dict):
                result.errors.append(f"ref '{ref_id}' 必须是对象")
                continue
            if "role" not in info:
                result.warnings.append(f"ref '{ref_id}' 建议包含 'role' 字段")

        # 检查 url 字段
        url = data.get("url")
        if url and not isinstance(url, str):
            result.errors.append("url 必须是字符串")

        return result

    @classmethod
    def validate_test_case(cls, text: str) -> ValidationResult:
        """
        对测试用例 Markdown 文本进行基本检查。

        检查内容：
          - 用例内容是否为空
          - 是否包含"步骤"章节
          - 是否包含"预期结果"章节
          - 是否包含编号步骤（如 1. 2. 3.）

        参数:
            text: 测试用例的 Markdown 文本

        返回:
            ValidationResult
        """
        result = ValidationResult()
        # 检查是否为空
        if not text or not isinstance(text, str):
            result.errors.append("测试用例内容为空")
            return result

        # 检查是否包含"步骤"章节
        has_steps = re.search(r'(?:步骤|Steps|steps)[：:]', text)
        has_expected = re.search(r'(?:预期|预期结果|Expected|expected)[：:]', text)

        if not has_steps:
            result.warnings.append("测试用例未找到'步骤'章节，可能解析不完整")
        if not has_expected:
            result.warnings.append("测试用例未找到'预期结果'章节")

        # 检查是否有编号步骤（标准格式：1. xxx）
        step_count = len(re.findall(r'(?:^|\n)\s*\d+[.、．]\s+', text))
        if step_count == 0:
            result.warnings.append("测试用例没有编号步骤（如 1. 2. 3.）")

        return result


# ════════════════════════════════════════════════════════════════════════════════
# 2. 数据伪造器 — DataFaker
# ════════════════════════════════════════════════════════════════════════════════

class DataFaker:
    """
    数据伪造器 — 将测试用例中的占位符替换为真实数据。

    支持的占位符及示例：

        {random_name}         → 'user_a3f8k2'
        {random_email}        → 'test_a3f8k2@example.com'
        {random_phone}        → '13812345678'
        {timestamp}           → '20260530_184922'
        {date_today}          → '2026-05-30'
        {uuid}                → '550e8400-e29b-41d4-a716-446655440000'
        {random_str:N}        → 随机 N 位字符串
        {random_int:min,max}  → 随机整数

    同一次运行中，相同的占位符会生成一致的值（通过 _context 缓存），
    确保步骤1和步骤2使用的 {random_name} 是相同的用户名。

    使用示例:
        faker = DataFaker()
        text = faker.render("填入 user_{random_name}")
        # 结果: "填入 user_user_a3f8k2"
        print(faker.get_context())
        # 输出: {"{random_name}": "user_a3f8k2"}
    """

    # 占位符正则: 匹配 {xxx} 或 {xxx:参数} 格式
    PLACEHOLDER_PATTERN = re.compile(r'\{(\w+)(?::([^}]+))?\}')

    def __init__(self, seed: Optional[int] = None):
        """
        初始化 DataFaker。

        参数:
            seed: 随机种子，不传则使用当前时间戳。
                  传入固定种子可确保多次运行生成相同的"随机"数据。
        """
        self._seed = seed or int(time.time())
        self._rng = random.Random(self._seed)
        self._context: Dict[str, str] = {}

    def reset(self, seed: Optional[int] = None):
        """
        重置状态，清空已生成的缓存数据。

        参数:
            seed: 新的随机种子
        """
        self._seed = seed or int(time.time())
        self._rng = random.Random(self._seed)
        self._context = {}

    def _random_suffix(self, length: int = 6) -> str:
        """生成一个随机后缀字符串，用于构建 variou 类型的随机名。"""
        return ''.join(self._rng.choices(string.ascii_lowercase + string.digits, k=length))

    def _generate(self, name: str, param: Optional[str] = None) -> str:
        """
        根据占位符名称生成对应的值。

        参数:
            name:  占位符名称（如 random_name, timestamp）
            param: 占位符参数（如 {random_str:8} 中的 "8"）

        返回:
            生成的字符串值
        """
        if name == "random_name":
            # 生成随机用户名
            return f"user_{self._random_suffix()}"
        elif name == "random_email":
            # 生成随机邮箱
            return f"test_{self._random_suffix()}@example.com"
        elif name == "random_phone":
            # 生成随机手机号
            prefix = self._rng.choice(["138", "139", "150", "186", "189"])
            return f"{prefix}{self._rng.randint(10000000, 99999999)}"
        elif name == "timestamp":
            # 生成当前时间戳（格式: YYYYMMDD_HHMMSS）
            return time.strftime("%Y%m%d_%H%M%S")
        elif name == "date_today":
            # 生成今日日期
            return time.strftime("%Y-%m-%d")
        elif name == "uuid":
            # 生成标准 UUID v4
            return str(_uuid.uuid4())
        elif name == "random_str":
            # 生成指定位数的随机字符串
            n = int(param) if param and param.isdigit() else 8
            return ''.join(self._rng.choices(string.ascii_letters + string.digits, k=n))
        elif name == "random_int":
            # 生成指定范围内的随机整数
            if param and ',' in param:
                parts = param.split(',')
                lo, hi = int(parts[0]), int(parts[1])
            else:
                lo, hi = 1, 9999
            return str(self._rng.randint(lo, hi))
        else:
            # 未知占位符，原样返回
            return f"{{{name}:{param}}}"

    def render(self, text: str) -> str:
        """
        替换文本中所有的占位符。

        相同占位符在同一次运行中生成相同的值（通过缓存保证）。
        例如：两次出现 {random_name} 会生成相同的用户名。

        参数:
            text: 包含占位符的原始文本

        返回:
            替换后的文本
        """
        def _replacer(match: re.Match) -> str:
            key = match.group(0)  # 完整的占位符字符串，如 "{random_name}"
            if key not in self._context:
                # 首次遇到，生成值并缓存
                self._context[key] = self._generate(match.group(1), match.group(2))
            return self._context[key]

        return self.PLACEHOLDER_PATTERN.sub(_replacer, text)

    def get_context(self) -> Dict[str, str]:
        """
        获取当前所有已生成的占位符值。

        可用于日志记录或生成 fixture 代码。

        返回:
            {占位符: 生成值} 的字典
        """
        return dict(self._context)

    def to_python_code(self) -> str:
        """
        将当前生成的占位符值转换为 Python 变量赋值代码。

        生成的代码片段可以直接嵌入测试脚本中使用。

        示例输出:
            # === Dynamic test data (generated by DataFaker) ===
            data = 'user_a3f8k2'           # from {random_name}
            data_1 = 'test_a3f8k2@ema...'  # from {random_email}
        """
        lines = ["# === Dynamic test data (generated by DataFaker) ==="]
        for i, (key, val) in enumerate(self._context.items()):
            var_name = f"data_{i}" if i > 0 else "data"
            lines.append(f'{var_name} = {repr(val)}  # from {key}')
        return '\n'.join(lines)


# ════════════════════════════════════════════════════════════════════════════════
# 3. 场景上下文 — ScenarioContext
# ════════════════════════════════════════════════════════════════════════════════

class ScenarioContext:
    """
    场景上下文管理器 — 用于在测试步骤间传递数据。

    典型的应用场景：
      步骤1: 新增用户 → 保存生成的用户名到上下文
      步骤2: 查询该用户 → 从上下文取出用户名

    使用示例:
        # 在 Page 对象中
        ctx = ScenarioContext()
        ctx.set("created_username", "user_abc123", "步骤1创建的用户")

        # 在后续步骤中
        username = ctx.get("created_username")
    """

    def __init__(self):
        """初始化空的上下文存储。"""
        self._store: Dict[str, Any] = {}
        self._step_index = 0

    def set(self, key: str, value: Any, description: str = ""):
        """
        向上下文中存入一个值。

        参数:
            key:         数据键名（后续通过该键读取）
            value:       要存储的数据
            description: 描述信息，便于日志和调试
        """
        self._store[key] = {
            "value": value,
            "step": self._step_index,
            "desc": description,
        }

    def get(self, key: str, default: Any = None) -> Any:
        """
        从上下文读取一个值。

        参数:
            key:     要读取的键名
            default: 键不存在时返回的默认值

        返回:
            存储的值，或默认值
        """
        if key in self._store:
            return self._store[key]["value"]
        return default

    def next_step(self):
        """前进到下一步（用于步数计数）。"""
        self._step_index += 1

    @property
    def all_data(self) -> Dict[str, Any]:
        """获取所有已存储的数据（简化格式）。"""
        return {k: v["value"] for k, v in self._store.items()}

    def to_fixture_code(self) -> str:
        """
        生成 pytest fixture 代码片段。

        该代码片段可以作为生成的测试脚本的一部分，
        用于在测试运行前预置测试数据。

        返回:
            可直接写入测试文件的 fixture 代码
        """
        lines = [
            "@pytest.fixture",
            "def scenario_context():",
            '    """Test data context shared across steps."""',
            "    ctx = ScenarioContext()",
        ]
        for key, info in self._store.items():
            val_repr = repr(info["value"])
            desc = info.get("desc", "")
            comment = f"  # {desc}" if desc else ""
            lines.append(f'    ctx.set({repr(key)}, {val_repr}){comment}')
        lines.append("    return ctx")
        return '\n'.join(lines)
