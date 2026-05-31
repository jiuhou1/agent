"""
╔══════════════════════════════════════════════════════════════════╗
║  Modeler Module — Page Object 建模器                            ║
║  将解析后的数据（测试用例步骤 + 页面元素）设计为 Page Object 模型， ║
║  为每个页面生成对应的类和方法定义。                               ║
╚══════════════════════════════════════════════════════════════════╝

职责:
  1. 将测试步骤与页面元素进行匹配
  2. 确定需要生成哪些 Page 类
  3. 为每个 Page 类分配方法和属性
  4. 生成断言方法（预期结果自动检测）

流程:
  ParserResult
      ↓ 步骤-元素匹配
  step → element 映射表
      ↓ 按页面分组
  {page_url: [(step, element), ...]}
      ↓ 生成方法
  PageClass(name=..., elements=[], methods=[])
"""

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from .parser import (
    Step, TestCase, PageSnapshot, PageElement,
    ParserResult, ConfigBundle,
)


# ════════════════════════════════════════════════════════════════════════════════
# 数据模型 — 建模阶段的数据结构
# ════════════════════════════════════════════════════════════════════════════════

@dataclass
class PageMethod:
    """
    页面方法模型 — 表示 Page 类中的一个方法。

    由 Modeler 根据测试步骤和页面元素匹配生成。

    Attributes:
        name:              方法名（如 "click_add", "fill_username"）
        action_type:       操作类型（click, fill, select, assert 等）
        ref_id:            目标元素的 ref 标识
        target_name:       元素的人类可读名称
        has_value_param:   是否需要 value 参数（如 fill 方法需要接受输入文本）
        value_description: value 参数的描述
        return_type:       返回类型（通常为 None）
        description:       方法描述
        is_assertion:      是否为断言方法
        needs_wait:        执行前是否需要等待元素
        screenshot_before: 执行前是否需要截图
    """
    name: str
    action_type: str
    ref_id: str
    target_name: str
    has_value_param: bool = False
    value_description: str = ""
    return_type: str = "None"
    description: str = ""
    is_assertion: bool = False
    needs_wait: bool = True
    screenshot_before: bool = False


@dataclass
class PageClass:
    """
    页面类模型 — 表示一个 Page Object 类。

    对应页面快照中的一个页面，包含该页面的所有元素和方法。

    Attributes:
        name:         类名（如 "UserPage", "LoginPage"）
        ref_snapshot: 引用的页面快照
        elements:     页面元素列表
        methods:      页面方法列表
        description:  类描述
    """
    name: str
    ref_snapshot: PageSnapshot
    elements: List[PageElement] = field(default_factory=list)
    methods: List[PageMethod] = field(default_factory=list)
    description: str = ""

    @property
    def file_name(self) -> str:
        """
        生成蛇形命名（snake_case）的文件名。

        例如:
          "UserPage"     → "user_page.py"
          "LoginPage"    → "login_page.py"
          "UsersPage"    → "users_page.py"

        返回:
            文件名（如 "user_page.py"）
        """
        s = re.sub(r'(?<=[a-z])(?=[A-Z])', '_', self.name)
        s = s.lower().replace('page', '').strip('_')
        return (s + '_page.py') if s else 'page.py'


@dataclass
class ModelResult:
    """
    建模结果 — 包含所有生成的 Page 类及相关信息。

    Attributes:
        page_classes:     生成的页面类列表
        main_page:        主页面（包含最多操作步骤的页面）
        all_refs_covered: 是否所有步骤都已匹配到元素
        unmapped_steps:   未匹配到元素的步骤列表
        warnings:         建模过程中的警告
    """
    page_classes: List[PageClass] = field(default_factory=list)
    main_page: Optional[PageClass] = None
    all_refs_covered: bool = True
    unmapped_steps: List[Step] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


# ════════════════════════════════════════════════════════════════════════════════
# Page Object 建模器 — PageModeler
# ════════════════════════════════════════════════════════════════════════════════

class PageModeler:
    """
    Page Object 建模器 — 根据解析结果设计 Page Object 模型。

    处理流程:
      1. 遍历测试步骤，模糊匹配对应的页面元素
      2. 按 URL 分组，每个 URL 对应一个 PageClass
      3. 为每个匹配生成 PageMethod，包含方法名和参数
      4. 添加工具方法（如 wait_until_loaded）
      5. 根据预期结果生成断言方法

    模糊匹配策略:
      - 精确名称匹配: 100分
      - Ref ID 匹配: 90分
      - 名称包含匹配: 80分
      - 描述匹配: 70分
      - 角色兜底（点击→按钮）: 30分
      - 低于30分视为未匹配
    """

    # 动作类型 → 方法名模板
    _ACTION_METHOD_TEMPLATES = {
        "click":     "click_{target}",
        "fill":      "fill_{target}",
        "select":    "select_{target}",
        "check":     "check_{target}",
        "navigate":  "navigate",
        "assert":    "assert_{target}",
        "wait":      "wait_for_{target}",
        "upload":    "upload_to_{target}",
        "hover":     "hover_{target}",
    }

    def __init__(self, result: ParserResult):
        """
        初始化建模器。

        参数:
            result: 解析器输出的结果（包含测试用例、页面快照、配置）
        """
        self.test_case = result.test_case
        self.snapshots = result.page_snapshots
        self.config = result.config
        self.warnings: List[str] = []

    # ── 元素匹配 ────────────────────────────────────────────────────────────────

    def _match_element(self, step: Step) -> Optional[Tuple[PageSnapshot, PageElement]]:
        """
        用模糊匹配找到与测试步骤最匹配的页面元素。

        匹配优先级:
          1. 元素名称 == 步骤目标（精确匹配）
          2. 元素 ref_id == 步骤目标
          3. 步骤目标包含在元素名称中（或反之）
          4. 步骤目标包含在元素描述中
          5. 动作类型与元素角色匹配（如 click → button）

        参数:
            step: 待匹配的测试步骤

        返回:
            (snapshot, element) 匹配到的页面快照和元素，
            如果未找到匹配返回 None
        """
        best_match = None
        best_score = 0

        step_target_lower = step.target.lower().strip()

        # 遍历所有页面快照的所有元素
        for snapshot in self.snapshots:
            for element in snapshot.elements:
                score = 0

                # 1. 精确名称匹配（100分）
                if element.name and step_target_lower == element.name.lower():
                    score = 100
                # 2. 名称包含匹配（80分）
                elif element.name and (
                    step_target_lower in element.name.lower()
                    or element.name.lower() in step_target_lower
                ):
                    score = 80
                # 3. Ref ID 匹配（90分）
                elif step_target_lower == element.ref_id.lower():
                    score = 90
                # 4. 描述匹配（70分）
                elif element.description and (
                    step_target_lower in element.description.lower()
                    or element.description.lower() in step_target_lower
                ):
                    score = 70

                # 5. 角色兜底：点击步骤匹配到按钮元素（30分）
                if score > 0 or (step.action == "click" and element.role == "button"):
                    score = max(score, 30)

                # 更新最佳匹配
                if score > best_score:
                    best_score = score
                    best_match = (snapshot, element)

        # 只有分数 >= 30 才认为是有效匹配
        return best_match if best_score >= 30 else None

    # ── 方法名生成 ──────────────────────────────────────────────────────────────

    def _generate_method_name(self, action: str, element: PageElement) -> str:
        """
        根据操作类型和元素生成 Python 方法名。

        规则:
          - 使用英文名称（中文自动翻译）
          - 避免前缀重复（如 click_click_add → click_add）
          - 去除多余的下划线

        示例:
          action="click", element.name="新增" → "click_add"
          action="fill",  element.name="用户名" → "fill_username"

        参数:
            action:  操作类型
            element: 目标元素

        返回:
            合法的 Python 方法名
        """
        template = self._ACTION_METHOD_TEMPLATES.get(action, "operate_{target}")

        # 获取元素的建议方法名
        target_var = element.to_page_method()
        # 提取动作后面的部分（如 "click_add" → "add"）
        if '_' in target_var:
            parts = target_var.split('_', 1)
            if len(parts) > 1:
                target_var = parts[1]
            else:
                target_var = parts[0]
        else:
            target_var = element.python_var

        # 清理: 去掉动作前缀和多余下划线
        target_var = re.sub(r'^(click|fill|select|check)_', '', target_var)
        target_var = target_var.strip('_')
        if not target_var:
            target_var = element.ref_id

        return template.replace("{target}", target_var)

    # ── 步骤到方法的转换 ────────────────────────────────────────────────────────

    def _generate_method(self, step: Step, element: PageElement, snapshot: PageSnapshot) -> PageMethod:
        """
        将一个测试步骤转换成一个页面方法定义。

        参数:
            step:     测试步骤
            element:  匹配到的页面元素
            snapshot: 元素所属的页面快照

        返回:
            PageMethod 对象（包含方法名、参数、行为描述）
        """
        method_name = self._generate_method_name(step.action, element)

        is_assert = (step.action == "assert" or step.is_assertion)
        has_value = step.action in ("fill", "select") and bool(step.value)

        method = PageMethod(
            name=method_name,
            action_type=step.action,
            ref_id=element.ref_id,
            target_name=element.name or element.ref_id,
            has_value_param=has_value or bool(step.dynamic_placeholders),
            value_description=step.value if step.value else "",
            return_type="None",
            description=step.description,
            is_assertion=is_assert,
            needs_wait=not is_assert,  # 断言有独立的等待逻辑
            screenshot_before=(step.action == "click"),  # 点击前截图便于记录
        )
        return method

    # ── 主建模方法 ──────────────────────────────────────────────────────────────

    def model(self) -> ModelResult:
        """
        执行建模流程，生成完整的 Page Object 模型。

        流程:
          1. 遍历所有测试步骤，逐个匹配页面元素
          2. 按页面对匹配结果分组
          3. 为每个页面生成 PageClass，包括元素和方法
          4. 识别主页面
          5. 根据预期结果生成断言方法

        返回:
            ModelResult — 包含所有页面类、未匹配步骤、警告
        """
        result = ModelResult()
        # page_methods: {page_url: [(step, element, snapshot), ...]}
        page_methods: Dict[str, List[Tuple[Step, PageElement, PageSnapshot]]] = {}
        covered_steps: Set[int] = set()

        # ── Step 1: 为每个步骤匹配元素 ─────────────────────────────────────
        for step in self.test_case.steps:
            match = self._match_element(step)
            if match:
                snapshot, element = match
                page_key = snapshot.url or "default_page"
                if page_key not in page_methods:
                    page_methods[page_key] = []
                page_methods[page_key].append((step, element, snapshot))
                covered_steps.add(step.index)
            else:
                result.unmapped_steps.append(step)

        # 记录未匹配警告
        if result.unmapped_steps:
            self.warnings.append(
                f"以下步骤未匹配到页面元素: "
                + "; ".join(f"[{s.index}] {s.description[:30]}" for s in result.unmapped_steps)
            )

        # ── Step 2: 为每个页面创建 PageClass ────────────────────────────────
        for page_key, items in page_methods.items():
            snapshot = items[0][2]  # 同一组共享同一个 snapshot
            page_name = self._page_name_from_url(page_key)

            page_class = PageClass(
                name=page_name,
                ref_snapshot=snapshot,
                elements=list(snapshot.elements),
                description=f"Page Object for {snapshot.url or page_key}",
            )

            # ── Step 3: 生成方法（保持步骤顺序，去重）─────────────────────
            seen_methods: Set[str] = set()
            for step, element, _ in items:
                method = self._generate_method(step, element, snapshot)
                if method.name not in seen_methods:
                    page_class.methods.append(method)
                    seen_methods.add(method.name)

            # ── 添加工具方法 ────────────────────────────────────────────────
            page_class.methods.extend(self._generate_utility_methods(snapshot))

            result.page_classes.append(page_class)

        # ── Step 4: 确定主页面（包含最多非 wait_for 方法的页面）─────────────
        if result.page_classes:
            result.main_page = max(
                result.page_classes,
                key=lambda p: len([m for m in p.methods if not m.name.startswith('wait_for')])
            )

        # ── Step 5: 根据预期结果生成断言方法 ────────────────────────────────
        if self.test_case.expected:
            self._add_expected_result_methods(result)

        result.all_refs_covered = len(result.unmapped_steps) == 0
        result.warnings = self.warnings
        return result

    # ── URL → 页面类名 ──────────────────────────────────────────────────────────

    def _page_name_from_url(self, url: str) -> str:
        """
        从 URL 提取有意义的页面类名。

        示例:
          "http://test.com/user"    → "UserPage"
          "http://test.com/login"   → "LoginPage"
          "http://test.com/"        → "MainPage"

        参数:
            url: 页面 URL

        返回:
            Page 类名（如 "UserPage"）
        """
        url = url.rstrip('/')
        if '/' in url:
            last_seg = url.rsplit('/', 1)[-1]
        else:
            last_seg = url

        name = re.sub(r'[^a-zA-Z0-9]', ' ', last_seg)
        name = ' '.join(word.capitalize() for word in name.split() if word)
        # 去掉常见的文件后缀
        name = re.sub(r'(Html|Php|Aspx|Jsp|Do|Action)$', '', name, flags=re.IGNORECASE)
        if not name:
            name = "Main"
        return f"{name}Page"

    # ── 工具方法生成 ────────────────────────────────────────────────────────────

    def _generate_utility_methods(self, snapshot: PageSnapshot) -> List[PageMethod]:
        """
        为页面类生成通用的工具方法。

        当前只生成一个 wait_until_loaded 方法，用于等待页面加载完成。

        参数:
            snapshot: 页面快照

        返回:
            PageMethod 列表
        """
        methods = []
        if snapshot.elements:
            first_element = snapshot.elements[0]
            methods.append(PageMethod(
                name="wait_until_loaded",
                action_type="wait",
                ref_id=first_element.ref_id,
                target_name="page_loaded",
                description="等待页面加载完成",
                is_assertion=True,
            ))
        return methods

    # ── 断言方法生成 ────────────────────────────────────────────────────────────

    def _add_expected_result_methods(self, result: ModelResult):
        """
        根据预期结果文本生成对应的断言方法。

        自动检测逻辑:
          - 如果预期结果包含"成功"/"失败"/"提示"/"toast"等关键词，
            生成 assert_success_toast() 方法
          - 始终生成 assert_page_contains(text) 通用断言方法

        参数:
            result: 待添加断言方法的建模结果（会直接修改 result 中的页面类）
        """
        expected = self.test_case.expected
        if not result.main_page:
            return

        # 检测预期结果是否涉及提示/弹窗
        toast_keywords = ["提示", "成功", "失败", "toast", "消息", "通知", "弹出"]
        is_toast = any(kw in expected for kw in toast_keywords)

        if is_toast:
            # 找到一个合适的元素作为 toast 断言目标
            main_pg = result.main_page
            toast_ref = ""
            for el in main_pg.elements:
                if el.role in ("heading", "text", "paragraph"):
                    toast_ref = el.ref_id
                    break
            if not toast_ref and main_pg.elements:
                toast_ref = main_pg.elements[0].ref_id

            # 添加 toast 断言方法
            result.main_page.methods.append(PageMethod(
                name="assert_success_toast",
                action_type="assert",
                ref_id=toast_ref,
                target_name="success_toast",
                description=f"断言成功提示: {expected[:50]}",
                is_assertion=True,
                needs_wait=True,
            ))

        # 始终添加一个通用文本断言方法
        result.main_page.methods.append(PageMethod(
            name="assert_page_contains",
            action_type="assert",
            ref_id="",
            target_name="page_text",
            description=f"断言页面包含文本: {expected[:50]}",
            is_assertion=True,
            has_value_param=True,
            value_description=expected,
            needs_wait=True,
        ))


# 确保 re 模块可用
import re
