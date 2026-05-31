"""
╔══════════════════════════════════════════════════════════════════╗
║  Parser Module — 解析器模块                                     ║
║  将用户输入的 Markdown 测试用例、JSON 页面快照、YAML 配置文件    ║
║  解析为结构化的 Python 数据模型，供 Modeler 和 Generator 使用    ║
╚══════════════════════════════════════════════════════════════════╝

解析流程:
  用户输入                    解析后
  ─────────                  ────────
  测试用例 Markdown    →     TestCase(title, steps[], expected)
  页面快照 JSON        →     PageSnapshot(url, elements[])
  配置文件 YAML        →     ConfigBundle(accounts, urls, settings)

  MasterParser.parse_all() 统一编排三个子解析器:
    TestCaseParser.parse()      → 解析测试用例
    PageSnapshotParser.parse()  → 解析页面快照
    ConfigParser.parse_dict()   → 解析配置
"""

import re
import json
import yaml
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


# ════════════════════════════════════════════════════════════════════════════════
# 数据模型定义 — Data Models
# ════════════════════════════════════════════════════════════════════════════════

@dataclass
class PageElement:
    """
    页面元素模型 — 表示页面上一个可交互的元素。

    对应页面快照 JSON 中的一个 ref 条目。

    Attributes:
        ref_id:     元素唯一标识符（如 "e1", "static_5"）
        role:       元素角色（button, textbox, link, checkbox 等）
        name:       元素名称（如 "新增", "用户名"）
        selector:   CSS/XPath 选择器（如 "#addBtn", "[data-testid='add']"）
        description: 业务描述（默认与 name 相同）
        is_iframe:  是否位于 iframe 中
        frame_ref:  iframe 的引用标识
    """
    ref_id: str
    role: str = ""
    name: str = ""
    selector: str = ""
    description: str = ""
    is_iframe: bool = False
    frame_ref: Optional[str] = None

    @property
    def python_var(self) -> str:
        """
        生成一个合法的 Python 变量名。

        如果有中文名称，则回退使用 ref_id（因为 Python 变量名不支持中文）。

        返回:
            合法的 Python 变量名（如 "e1", "el_username"）
        """
        name = self.name or self.ref_id
        # 将非字母数字下划线替换为下划线
        name = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fff_]', '_', name)
        name = re.sub(r'_+', '_', name).strip('_')
        # 如果以数字开头，加 el_ 前缀
        if not name or name[0].isdigit():
            name = f'el_{name}'
        # 中文名称回退为 ref_id
        if re.match(r'^[\u4e00-\u9fff]', name):
            name = self.ref_id
        return name

    def to_page_method(self) -> str:
        """
        根据元素角色和名称建议一个 Page 方法名（英文）。

        例如：
          - role="button", name="新增" → "click_add"
          - role="textbox", name="用户名" → "fill_username"
          - role="link", name="返回" → "click_back"
          - role="checkbox", name="" → "check_e1"

        返回:
            英文方法名（如 "click_add", "fill_username"）
        """
        # 角色 → 动作映射
        action_map = {
            "button": "click",
            "textbox": "fill",
            "link": "click",
            "checkbox": "check",
            "select": "select",
            "radio": "select",
            "textarea": "fill",
            "image": "click",
            "heading": "assert_text",
        }
        action = action_map.get(self.role, "operate")
        name = self.name or self.ref_id

        # 中文 → 英文翻译映射（覆盖常用 UI 元素名称）
        chinese_common = {
            # 操作按钮
            "新增": "add", "创建": "create", "保存": "save",
            "删除": "delete", "编辑": "edit", "修改": "modify",
            "查询": "search", "搜索": "search", "重置": "reset",
            "提交": "submit", "取消": "cancel", "返回": "back",
            # 登录相关
            "登录": "login", "注册": "register", "退出": "logout",
            # 输入字段
            "用户名": "username", "密码": "password", "邮箱": "email",
            "手机": "phone", "电话": "phone", "地址": "address",
            "名称": "name", "标题": "title", "描述": "description",
            # 弹窗
            "确定": "confirm", "确认": "confirm", "关闭": "close",
            # 导入导出
            "导入": "import", "导出": "export", "下载": "download",
            "上传": "upload", "预览": "preview", "打印": "print",
        }
        # 遍历映射表，找到匹配的中文词
        for zh, en in chinese_common.items():
            if zh in name:
                name = en
                break

        # 清理非字母数字字符
        name = re.sub(r'[^a-zA-Z0-9_]', '', name)
        # 去掉中文前缀
        name = re.sub(r'^(输入|点击|选择|按钮|链接)', '', name)
        if not name:
            name = self.ref_id
        return f"{action}_{name}"


@dataclass
class PageSnapshot:
    """
    页面快照模型 — 表示一个页面的所有可交互元素。

    对应一个 JSON 页面快照的数据。

    Attributes:
        url:        页面 URL
        title:      页面标题
        elements:   页面元素列表（从 refs 解析而来）
        raw_refs:   原始 refs 数据（保留备份）
    """
    url: str = ""
    title: str = ""
    elements: List[PageElement] = field(default_factory=list)
    raw_refs: Dict[str, Any] = field(default_factory=dict)

    @property
    def buttons(self) -> List[PageElement]:
        """获取所有按钮/链接/图片元素。"""
        return [e for e in self.elements if e.role in ("button", "link", "image")]

    @property
    def inputs(self) -> List[PageElement]:
        """获取所有输入型元素。"""
        return [e for e in self.elements if e.role in ("textbox", "textarea", "select", "checkbox", "radio")]

    def find_by_name(self, name_fragment: str) -> Optional[PageElement]:
        """按名称片段查找元素。"""
        for e in self.elements:
            if name_fragment in e.name or name_fragment in e.description:
                return e
        return None


@dataclass
class Step:
    """
    测试步骤模型 — 表示测试用例中的一个操作步骤。

    Attributes:
        index:               步骤序号（从 1 开始）
        action:              操作类型（click, fill, select, assert 等）
        target:              操作目标（元素名称或描述）
        value:               输入值（如填入的文本、选择的选项）
        description:         步骤的原始描述文本
        is_assertion:        是否为断言步骤（预期结果检查）
        dynamic_placeholders:步骤文本中检测到的占位符列表
    """
    index: int
    action: str
    target: str
    value: str = ""
    description: str = ""
    is_assertion: bool = False
    dynamic_placeholders: List[str] = field(default_factory=list)


@dataclass
class TestCase:
    """
    测试用例模型 — 表示一个完整的测试用例。

    Attributes:
        title:       用例标题
        precondition:前置条件
        steps:       测试步骤列表
        expected:    预期结果描述
        tags:        标签（如 smoke, regression）
        raw_text:    原始 Markdown 文本（保留备份）
    """
    title: str = ""
    precondition: str = ""
    steps: List[Step] = field(default_factory=list)
    expected: str = ""
    tags: List[str] = field(default_factory=list)
    raw_text: str = ""


@dataclass
class ConfigBundle:
    """
    配置包模型 — 聚合三种配置数据。

    Attributes:
        accounts: 账号配置（从 accounts.yaml 解析）
        urls:     URL 配置（从 urls.yaml 解析）
        settings: 运行设置（从 settings.yaml 解析）
    """
    accounts: Dict[str, Any] = field(default_factory=dict)
    urls: Dict[str, str] = field(default_factory=dict)
    settings: Dict[str, Any] = field(default_factory=dict)

    @property
    def browser(self) -> str:
        """获取配置的浏览器类型，默认 chromium。"""
        return self.settings.get("browser", "chromium")

    @property
    def timeout(self) -> int:
        """获取配置的超时时间（秒），默认 10。"""
        return int(self.settings.get("timeout", 10))

    @property
    def headless(self) -> bool:
        """获取是否无头模式，默认 True。"""
        return bool(self.settings.get("headless", True))


@dataclass
class ParserResult:
    """
    解析结果模型 — 三个解析器的输出汇总。

    Attributes:
        test_case:      解析后的测试用例
        page_snapshots: 解析后的页面快照列表（支持多页面）
        config:         解析后的配置包
        warnings:       解析过程中的警告信息
    """
    test_case: TestCase = field(default_factory=TestCase)
    page_snapshots: List[PageSnapshot] = field(default_factory=list)
    config: ConfigBundle = field(default_factory=ConfigBundle)
    warnings: List[str] = field(default_factory=list)


# ════════════════════════════════════════════════════════════════════════════════
# 页面快照解析器 — PageSnapshotParser
# ════════════════════════════════════════════════════════════════════════════════

class PageSnapshotParser:
    """
    页面快照解析器 — 将 JSON 格式的页面快照解析为 PageSnapshot 对象。

    输入格式:
        {
            "url": "http://test.com/user",
            "title": "用户管理",
            "refs": {
                "e1": {"role": "button", "name": "新增", "selector": "#addBtn"},
                "e2": {"role": "textbox", "name": "用户名"}
            }
        }

    输出:
        PageSnapshot 对象，其中 elements 列表包含每个 ref 对应的 PageElement
    """

    @classmethod
    def parse(cls, data: Any) -> Tuple[PageSnapshot, List[str]]:
        """
        解析页面快照数据。

        参数:
            data: JSON 字符串 或 已解析的 dict

        返回:
            (PageSnapshot, warnings) — 解析后的页面快照和警告列表
        """
        warnings = []
        snapshot = PageSnapshot()

        # 如果输入是 JSON 字符串，先解析
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except json.JSONDecodeError as e:
                warnings.append(f"页面快照 JSON 解析失败: {e}")
                return snapshot, warnings

        # 提取基本信息
        snapshot.url = data.get("url", "")
        snapshot.title = data.get("title", "")
        snapshot.raw_refs = data.get("refs", {})

        refs = data.get("refs", {})
        if not isinstance(refs, dict):
            warnings.append("refs 并非对象格式")
            return snapshot, warnings

        # 逐条解析 ref
        for ref_id, info in refs.items():
            if not isinstance(info, dict):
                warnings.append(f"ref '{ref_id}' 格式异常，跳过")
                continue

            # 创建 PageElement 对象
            element = PageElement(
                ref_id=ref_id,
                role=info.get("role", ""),
                name=info.get("name", ""),
                selector=info.get("selector", f'[data-ref="{ref_id}"]'),
                description=info.get("description", info.get("name", "")),
                is_iframe=info.get("is_iframe", False),
                frame_ref=info.get("frame_ref"),
            )
            # 如果 description 为空，用 name 或 ref_id 填充
            if not element.description:
                element.description = element.name or element.ref_id
            snapshot.elements.append(element)

        return snapshot, warnings


# ════════════════════════════════════════════════════════════════════════════════
# 测试用例解析器 — TestCaseParser
# ════════════════════════════════════════════════════════════════════════════════

class TestCaseParser:
    """
    测试用例解析器 — 将 Markdown 格式的测试用例解析为 TestCase 对象。

    支持的格式:
      ## 用例: 新增用户
      前置条件：已登录
      步骤：
      1. 点击【新增】按钮
      2. 在【用户名】输入框填入 user_{random_name}
      3. 点击【保存】
      预期结果：页面显示"保存成功"

    也支持简化的纯文本格式:
      1.点击新增
      2.填入用户名 test_user
    """

    # 中文 → 英文动作关键词映射
    ACTION_KEYWORDS = {
        "点击": "click", "单击": "click", "双击": "dblclick",
        "输入": "fill", "填入": "fill", "填写": "fill",
        "选择": "select", "勾选": "check",
        "打开": "navigate", "访问": "navigate", "跳转": "navigate",
        "断言": "assert", "验证": "assert", "检查": "assert",
        "等待": "wait", "暂停": "wait",
        "上传": "upload", "下载": "download",
        "悬停": "hover", "右键": "right_click",
        "滚动": "scroll", "拖拽": "drag",
    }

    # 占位符正则: 匹配 {xxx} 或 {xxx:参数}
    PLACEHOLDER_PATTERN = re.compile(r'\{(\w+)(?::([^}]+))?\}')

    @classmethod
    def _detect_action(cls, text: str) -> str:
        """
        从步骤文本中检测操作类型。

        策略：
          1. 先尝试英文关键词匹配（如 "click", "fill", "navigate"）
          2. 再尝试中文关键词匹配（如 "点击", "输入", "打开"）

        参数:
            text: 步骤文本

        返回:
            动作类型标识（click, fill, select, assert 等）
        """
        text_lower = text.lower()

        # 英文关键词匹配
        if text_lower.startswith(("click", "tap", "press")):
            return "click"
        if text_lower.startswith(("fill", "enter", "type", "input")):
            return "fill"
        if text_lower.startswith(("select", "choose", "pick")):
            return "select"
        if text_lower.startswith(("check", "tick", "enable")):
            return "check"
        if text_lower.startswith(("navigate", "go to", "open", "visit")):
            return "navigate"
        if text_lower.startswith(("assert", "verify", "check", "expect", "should")):
            return "assert"
        if text_lower.startswith(("wait", "pause", "sleep")):
            return "wait"

        # 中文关键词匹配
        for zh, en in cls.ACTION_KEYWORDS.items():
            if zh in text:
                return en

        # 无法识别则返回通用操作
        return "operate"

    @classmethod
    def _extract_target_and_value(cls, text: str, action: str) -> Tuple[str, str]:
        """
        从步骤文本中提取操作目标（元素名）和输入值。

        示例:
          "在【用户名】输入框填入 user_test"
            → target="用户名", value="user_test"

          "点击【新增】按钮"
            → target="新增", value=""

          "填入 'Hello World'"
            → target="", value="Hello World"

        参数:
            text:   步骤文本（已去除动作前缀）
            action: 动作类型（用于辅助判断）

        返回:
            (target, value) — 操作目标和输入值
        """
        text = text.strip()

        # 去掉中文动作前缀（如"在"、"到"等引导词）
        for prefix in ["点击", "单击", "输入", "填入", "填写", "选择", "勾选",
                        "等待", "验证", "断言", "检查", "滚动到", "拖拽"]:
            if text.startswith(prefix):
                text = text[len(prefix):]
                break

        value = ""

        # 匹配引号内的值: 填入 "xxx" 或 填写 'xxx'
        quote_match = re.search(r'["\'""]([^"\'""]+)["\'""]', text)
        if quote_match:
            value = quote_match.group(1)
            text = text.replace(quote_match.group(0), "").strip()

        # 匹配 "填入/填写 xxx" 模式（xxx 为行末的最后一个词）
        if not value:
            fill_match = re.search(r'(?:填入|填写)\s*["]?(.+?)["]?\s*$', text)
            if fill_match:
                value = fill_match.group(1).strip()
                text = text.replace(fill_match.group(0), "").strip()

        # 匹配 "为 xxx" / "是 xxx" 模式
        if not value:
            value_match = re.search(r'[为是]"?([^"「」【】\s，,。.]*)"?', text)
            if value_match:
                value = value_match.group(1)

        # 清理目标文本：去掉括号和标点
        target = text.strip().strip("。，,.").replace("【", "").replace("】", "")
        target = re.sub(r'^[「」【】\[\]""''()（）]+', '', target)
        target = re.sub(r'[「」【】\[\]""''()（）]+$', '', target)

        return target, value

    @classmethod
    def parse(cls, text: str) -> Tuple[TestCase, List[str]]:
        """
        解析完整的测试用例 Markdown 文本。

        解析步骤：
          1. 提取标题（## 开头的行）
          2. 提取前置条件
          3. 提取标签
          4. 提取带编号的操作步骤
          5. 提取预期结果

        参数:
            text: 测试用例的 Markdown 文本

        返回:
            (TestCase, warnings) — 解析后的测试用例和警告列表
        """
        warnings = []
        tc = TestCase(raw_text=text)

        # ── 提取标题 ────────────────────────────────────────────────────────
        title_match = re.search(r'##?\s*(?:用例[:：]?\s*)?(.+)', text)
        if title_match:
            tc.title = title_match.group(1).strip()
        else:
            tc.title = "未命名用例"
            warnings.append("未找到用例标题")

        # ── 提取前置条件 ────────────────────────────────────────────────────
        pre_match = re.search(r'(?:前置|前提|Precondition|precondition)[：:]\s*(.+?)(?:\n|$)', text, re.IGNORECASE)
        if pre_match:
            tc.precondition = pre_match.group(1).strip()

        # ── 提取标签 ────────────────────────────────────────────────────────
        tag_match = re.search(r'(?:标签|Tags|tags)[：:]\s*(.+)', text)
        if tag_match:
            tc.tags = [t.strip() for t in tag_match.group(1).split(",")]

        # ── 提取步骤（编号列表） ────────────────────────────────────────────
        # 匹配模式: "1. 步骤描述" 或 "1、步骤描述" 或 "1．步骤描述"
        step_pattern = re.findall(
            r'(?:^|\n)\s*(\d+)[.、．]\s*(.+?)(?=\n\s*\d+[.、．]|\n\s*(?:预期|断言|Expected)|$)',
            text,
            re.DOTALL
        )

        # 逐个解析步骤
        for idx, step_text in step_pattern:
            step_text = step_text.strip().replace('\n', ' ')
            action = cls._detect_action(step_text)
            target, value = cls._extract_target_and_value(step_text, action)

            # 检测占位符
            placeholders = cls.PLACEHOLDER_PATTERN.findall(step_text)
            placeholder_strs = [
                f"{{{p[0]}}}" if not p[1] else f"{{{p[0]}:{p[1]}}}"
                for p in placeholders
            ]

            # 创建 Step 对象
            step = Step(
                index=int(idx),
                action=action,
                target=target or step_text[:30],
                value=value,
                description=step_text,
                is_assertion=(action == "assert"),
                dynamic_placeholders=placeholder_strs,
            )
            tc.steps.append(step)

        # ── 兜底方案: 如果标准格式解析失败，尝试按行解析 ──────────────────
        if not tc.steps:
            lines = [l.strip() for l in text.split('\n') if l.strip()]
            for idx, line in enumerate(lines, 1):
                action = cls._detect_action(line)
                target, value = cls._extract_target_and_value(line, action)
                step = Step(
                    index=idx, action=action,
                    target=target or line[:30], value=value,
                    description=line,
                )
                tc.steps.append(step)

        # ── 提取预期结果 ────────────────────────────────────────────────────
        expected_match = re.search(
            r'(?:预期|预期结果|Expected)[：:]\s*(.+?)(?:\n(?:##|\Z)|\Z)',
            text, re.IGNORECASE | re.DOTALL
        )
        if expected_match:
            tc.expected = expected_match.group(1).strip().replace('\n', ' ')

        return tc, warnings


# ════════════════════════════════════════════════════════════════════════════════
# 配置解析器 — ConfigParser
# ════════════════════════════════════════════════════════════════════════════════

class ConfigParser:
    """
    配置解析器 — 将 YAML 配置文件解析为 ConfigBundle。

    支持从文件路径或字典加载。
    """

    @classmethod
    def parse_file(cls, path: str) -> Optional[Dict[str, Any]]:
        """
        从文件路径加载 YAML 配置。

        参数:
            path: YAML 文件路径

        返回:
            解析后的字典，文件不存在或解析失败返回 None
        """
        p = Path(path)
        if not p.exists():
            return None
        try:
            with open(p, 'r', encoding='utf-8') as f:
                return yaml.safe_load(f)
        except Exception as e:
            return None

    @classmethod
    def parse_dict(cls, data: Dict[str, Any]) -> ConfigBundle:
        """
        从字典解析配置。

        支持两种键名格式：
          - accounts/urls/settings（推荐）
          - account/url/setting（兼容旧版）

        参数:
            data: 包含 accounts/urls/settings 的字典

        返回:
            ConfigBundle 对象
        """
        bundle = ConfigBundle()
        bundle.accounts = data.get("accounts", data.get("account", {}))
        bundle.urls = data.get("urls", data.get("url", {}))
        bundle.settings = data.get("settings", data.get("setting", {}))
        return bundle


# ════════════════════════════════════════════════════════════════════════════════
# 主解析器 — MasterParser
# ════════════════════════════════════════════════════════════════════════════════

class MasterParser:
    """
    主解析器 — 统一编排三个子解析器，返回完整的 ParserResult。

    这是解析阶段的唯一入口，Modeler 和 Generator 不再需要单独调用子解析器。

    使用示例:
        result = MasterParser.parse_all(
            test_case_text="步骤：1.点击新增...",
            page_snapshot_data={"refs": {"e1": {"role": "button"}}},
            config_data={"settings": {"browser": "chromium"}}
        )
        print(result.test_case.title)
        print(len(result.page_snapshots))
    """

    @classmethod
    def parse_all(
        cls,
        test_case_text: str,
        page_snapshot_data: Any,
        config_data: Optional[Dict[str, Any]] = None,
    ) -> ParserResult:
        """
        解析所有输入数据。

        流程:
          1. 解析测试用例
          2. 解析页面快照
          3. 解析配置（如果提供）

        参数:
            test_case_text:     测试用例 Markdown 文本
            page_snapshot_data: 页面快照 JSON 数据（dict 或 list）
            config_data:        配置数据字典（可选）

        返回:
            ParserResult 包含所有解析结果
        """
        result = ParserResult()

        # ── 1. 解析测试用例 ─────────────────────────────────────────────────
        tc, tc_warnings = TestCaseParser.parse(test_case_text)
        result.test_case = tc
        result.warnings.extend([f"[用例] {w}" for w in tc_warnings])

        # ── 2. 解析页面快照 ─────────────────────────────────────────────────
        snapshots, snap_warnings = [], []
        if isinstance(page_snapshot_data, list):
            # 支持多页面快照
            for item in page_snapshot_data:
                s, w = PageSnapshotParser.parse(item)
                if s.url or s.elements:
                    snapshots.append(s)
                snap_warnings.extend(w)
        else:
            s, w = PageSnapshotParser.parse(page_snapshot_data)
            if s.url or s.elements:
                snapshots.append(s)
            snap_warnings.extend(w)
        result.page_snapshots = snapshots
        result.warnings.extend([f"[页面] {w}" for w in snap_warnings])

        # ── 3. 解析配置 ─────────────────────────────────────────────────────
        if config_data:
            result.config = ConfigParser.parse_dict(config_data)

        return result
