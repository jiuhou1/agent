"""
╔══════════════════════════════════════════════════════════════════╗
║  Generator Module — 代码生成引擎                                ║
║  将 POM 模型渲染为完整的 Python 测试项目文件                     ║
║  使用内置字符串模板（零外部依赖，无 Jinja2 等模板引擎）          ║
╚══════════════════════════════════════════════════════════════════╝

工作流程:
  1. CodeGenerator 接收 ModelResult（建模结果）
  2. 调用 render_base_page() → 生成 pages/base_page.py
  3. 调用 render_page_class() → 为每个页面类生成对应的 *_page.py
  4. 调用 render_test_case() → 生成 tests/test_main.py
  5. 输出 conftest.py, check_env.py, requirements.txt 等辅助文件

模板包含:
  - BASE_PAGE_TPL:    base_page.py 模板（原子操作 + 重试 + 等待 + 截图）
  - CONFTEST_TPL:     conftest.py 模板（pytest 配置 + fixture + 报告）
  - CHECK_ENV_TPL:    check_env.py 模板（环境版本检查）
  - PAGE_CLASS_TPL:   页面类模板（元素引用 + 方法体）
  - TEST_CASE_TPL:    测试用例模板（fixture + 步骤编排 + 断言）
  - REQUIREMENTS_TPL: 依赖列表模板

顶层函数:
  generate_project() — 一键总入口，编排 解析→校验→建模→生成 全流程
"""

import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field

from .parser import Step, TestCase, ConfigBundle, PageElement
from .modeler import PageClass, PageMethod, ModelResult


# ════════════════════════════════════════════════════════════════════════════════
# 1. 模板定义 — BASE_PAGE_TPL（基础页面类模板）
# ════════════════════════════════════════════════════════════════════════════════

BASE_PAGE_TPL = '''"""
Base Page Object — Atomic operations with retry, wait, screenshot, and logging.
All page classes inherit from this.

Framework: pytest + agent-browser (Playwright) + tenacity + loguru

┌─ 原子操作（带@retry重试）───┐
│ click(ref)                  │
│ fill(ref, text)             │
│ select(ref, option)         │
│ check(ref, bool)            │
│ assert_text(ref, expected)  │
│ navigate(url)               │
└─────────────────────────────┘
"""
import os
import time
from pathlib import Path
from typing import Optional, Tuple

# tenacity: 重试库，每个原子操作遇到异常时自动重试 3 次
from tenacity import retry, stop_after_attempt, wait_fixed, retry_if_exception_type
# loguru: 结构化日志，替代 print，输出格式: HH:mm:ss | LEVEL | function | message
from loguru import logger

# 配置 loguru 格式: 移除默认 handler，使用自定义格式
logger.remove()
logger.add(
    lambda msg: print(msg, end=""),
    format="<green>{{time:HH:mm:ss}}</green> | <level>{{level:^8}}</level> | <cyan>{{function}}</cyan> | <level>{{message}}</level>",
    level="TRACE",
)


class PageBase:
    """
    基础页面类 — 所有页面类的父类。

    提供:
      - 原子操作方法（click, fill, select 等）—— 每个方法自带 @retry 重试
      - 智能等待方法（wait_for_selector, wait_for_text）—— 非 time.sleep
      - 失败截图和页面源码保存
      - 结构化日志（loguru）

    子类只需定义元素选择器和业务方法，直接调用基类的原子操作即可。
    """

    # 截图和页面源码的保存目录
    SCREENSHOT_DIR = Path("reports/screenshots")
    PAGE_SOURCE_DIR = Path("reports/page_sources")

    def __init__(self, page, config: Optional[dict] = None):
        """
        初始化页面对象。

        参数:
            page:   agent-browser / Playwright 的 page 对象
            config: 配置字典，支持 timeout, base_url 等
        """
        self._page = page
        self._config = config or {}
        # 超时时间从配置中读取，默认 10 秒
        self._timeout = self._config.get("timeout", {{ timeout }})
        self._base_url = self._config.get("base_url", "")
        self._ensure_dirs()

    def _ensure_dirs(self):
        """确保截图和页面源码目录存在。"""
        self.SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        self.PAGE_SOURCE_DIR.mkdir(parents=True, exist_ok=True)

    # ── 截图 & 页面源码 ─────────────────────────────────────────────────────

    def _screenshot_name(self, action: str, status: str = "PASS") -> str:
        """
        生成截图文件名。

        命名规范: {操作名}_{PASS/FAIL}_{时间戳}.png

        参数:
            action: 操作描述（如 "click_add"）
            status: 状态（"PASS" 或 "FAIL"）

        返回:
            文件名（如 "click_add_PASS_20260530_184922.png"）
        """
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        safe_action = re.sub(r'[^a-zA-Z0-9_\\\\u4e00-\\\\u9fff]', '_', action)[:50]
        return f"{safe_action}_{status}_{timestamp}.png"

    def take_screenshot(self, action: str = "step", status: str = "PASS") -> str:
        """
        截图并保存到 reports/screenshots/ 目录。

        参数:
            action: 操作描述
            status: 状态（PASS/FAIL）

        返回:
            截图文件的相对路径
        """
        fname = self._screenshot_name(action, status)
        fpath = self.SCREENSHOT_DIR / fname
        try:
            self._page.screenshot(path=str(fpath))
            logger.info(f"📸 截图已保存: {fpath}")
        except Exception as e:
            logger.error(f"截图失败: {e}")
        return str(fpath)

    def save_page_source(self, action: str = "step") -> str:
        """
        保存当前页面的 HTML 源码，用于调试。

        参数:
            action: 操作描述

        返回:
            文件的相对路径
        """
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        safe_action = re.sub(r'[^a-zA-Z0-9_]', '_', action)[:50]
        fname = f"{safe_action}_source_{timestamp}.html"
        fpath = self.PAGE_SOURCE_DIR / fname
        try:
            content = self._page.content()
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(content)
            logger.info(f"📄 页面源码已保存: {fpath}")
        except Exception as e:
            logger.error(f"保存页面源码失败: {e}")
        return str(fpath)

    # ── 智能等待（非 time.sleep）────────────────────────────────────────────

    def wait_for_selector(self, ref: str, timeout: Optional[int] = None, state: str = "visible"):
        """
        等待元素达到指定状态（默认可见）。

        使用 Playwright 的 wait_for_selector，内部采用轮询机制，
        不是固定 time.sleep。

        参数:
            ref:     元素选择器
            timeout: 超时秒数（默认使用 self._timeout）
            state:   目标状态（visible / hidden / attached / detached）

        异常:
            AssertionError: 等待超时
        """
        t = timeout or self._timeout
        logger.trace(f"⏳ 等待元素可见: ref={ref}, timeout={t}s")
        try:
            self._page.wait_for_selector(ref, state=state, timeout=t * 1000)
            logger.trace(f"✅ 元素已可见: {ref}")
        except Exception as e:
            logger.error(f"❌ 等待元素超时: ref={ref}, timeout={t}s, error={e}")
            self.take_screenshot(f"wait_{ref}", "FAIL")
            raise AssertionError(f"等待元素 '{ref}' 超时 ({t}s): {e}")

    def wait_for_text(self, text: str, timeout: Optional[int] = None):
        """
        等待指定文本出现在页面上。

        参数:
            text:    要等待的文本
            timeout: 超时秒数
        """
        t = timeout or self._timeout
        logger.trace(f"⏳ 等待文本出现: '{text[:30]}...', timeout={t}s")
        try:
            self._page.wait_for_selector(f"text={text}", timeout=t * 1000)
            logger.trace(f"✅ 文本已出现: '{text[:30]}...'")
        except Exception as e:
            logger.error(f"❌ 等待文本超时: '{text[:30]}...'")
            self.take_screenshot(f"wait_text_{text[:20]}", "FAIL")
            raise AssertionError(f"等待文本 '{text}' 超时 ({t}s): {e}")

    def wait_for_url(self, url_pattern: str, timeout: Optional[int] = None):
        """
        等待 URL 匹配指定的模式。

        参数:
            url_pattern: URL 模式（支持正则）
            timeout:     超时秒数
        """
        t = timeout or self._timeout
        logger.trace(f"⏳ 等待 URL 匹配: '{url_pattern}', timeout={t}s")
        try:
            self._page.wait_for_url(url_pattern, timeout=t * 1000)
        except Exception as e:
            logger.error(f"❌ 等待 URL 超时: {url_pattern}")
            raise AssertionError(f"等待 URL '{url_pattern}' 超时 ({t}s): {e}")

    def wait_for_load_state(self, state: str = "networkidle", timeout: Optional[int] = None):
        """
        等待页面加载状态。

        参数:
            state:   加载状态（networkidle / domcontentloaded / load）
            timeout: 超时秒数
        """
        t = timeout or self._timeout
        logger.trace(f"⏳ 等待加载状态: {state}")
        self._page.wait_for_load_state(state, timeout=t * 1000)

    # ── 原子操作（每个方法都带 @retry 自动重试）─────────────────────────────

    @retry(
        stop=stop_after_attempt(3),        # 最多重试 3 次
        wait=wait_fixed(1),                # 每次重试间隔 1 秒
        retry=retry_if_exception_type(Exception),  # 任何异常都触发重试
        before_sleep=lambda retry_state: logger.warning(
            f"🔄 重试 #{retry_state.attempt_number}: {retry_state.outcome.exception()}"
        ),
    )
    def click(self, ref: str, description: str = ""):
        """
        点击元素。失败时自动重试 3 次。

        参数:
            ref:         元素选择器
            description: 元素描述（用于日志）
        """
        desc = description or ref
        logger.info(f"🖱  STEP: 点击 [{desc}]")
        self.wait_for_selector(ref)
        try:
            self._page.click(ref)
            logger.info(f"  ✅ 点击成功: [{desc}]")
        except Exception as e:
            self.take_screenshot(f"click_{desc}", "FAIL")
            raise RuntimeError(f"点击 [{desc}] 失败: {e}")

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_fixed(1),
        retry=retry_if_exception_type(Exception),
        before_sleep=lambda retry_state: logger.warning(
            f"🔄 重试 #{retry_state.attempt_number}: {retry_state.outcome.exception()}"
        ),
    )
    def fill(self, ref: str, text: str, description: str = ""):
        """
        在输入框中填入文本。失败时自动重试 3 次。

        参数:
            ref:         输入框选择器
            text:        要填入的文本
            description: 元素描述（用于日志）
        """
        desc = description or ref
        logger.info(f"✏️  STEP: 输入 [{desc}] = '{text}'")
        self.wait_for_selector(ref)
        try:
            self._page.fill(ref, text)
            logger.info(f"  ✅ 输入成功: [{desc}]")
        except Exception as e:
            self.take_screenshot(f"fill_{desc}", "FAIL")
            raise RuntimeError(f"输入 [{desc}] 失败: {e}")

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_fixed(1),
        retry=retry_if_exception_type(Exception),
        before_sleep=lambda retry_state: logger.warning(
            f"🔄 重试 #{retry_state.attempt_number}: {retry_state.outcome.exception()}"
        ),
    )
    def select(self, ref: str, option: str, description: str = ""):
        """
        从下拉菜单中选择选项。失败时自动重试 3 次。

        参数:
            ref:         下拉框选择器
            option:      要选择的选项值
            description: 元素描述
        """
        desc = description or ref
        logger.info(f"📋  STEP: 选择 [{desc}] = '{option}'")
        self.wait_for_selector(ref)
        try:
            self._page.select_option(ref, option)
            logger.info(f"  ✅ 选择成功: [{desc}]")
        except Exception as e:
            self.take_screenshot(f"select_{desc}", "FAIL")
            raise RuntimeError(f"选择 [{desc}] 失败: {e}")

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_fixed(1),
        retry=retry_if_exception_type(Exception),
        before_sleep=lambda retry_state: logger.warning(
            f"🔄 重试 #{retry_state.attempt_number}: {retry_state.outcome.exception()}"
        ),
    )
    def check(self, ref: str, checked: bool = True, description: str = ""):
        """
        勾选/取消勾选复选框。失败时自动重试 3 次。

        参数:
            ref:         复选框选择器
            checked:     True=勾选, False=取消勾选
            description: 元素描述
        """
        desc = description or ref
        action = "勾选" if checked else "取消勾选"
        logger.info(f"☑️  STEP: {action} [{desc}]")
        self.wait_for_selector(ref)
        try:
            self._page.set_checked(ref, checked)
            logger.info(f"  ✅ {action}成功: [{desc}]")
        except Exception as e:
            self.take_screenshot(f"check_{desc}", "FAIL")
            raise RuntimeError(f"{action} [{desc}] 失败: {e}")

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_fixed(1),
        retry=retry_if_exception_type(Exception),
        before_sleep=lambda retry_state: logger.warning(
            f"🔄 重试 #{retry_state.attempt_number}: {retry_state.outcome.exception()}"
        ),
    )
    def assert_text(self, ref: str, expected_text: str, description: str = ""):
        """
        断言元素包含指定文本。断言失败时不重试，直接截图报错。

        参数:
            ref:           元素选择器
            expected_text: 期望包含的文本
            description:   元素描述
        """
        desc = description or ref
        logger.info(f"🔍  CHECK: 断言 [{desc}] 包含 '{expected_text}'")
        self.wait_for_selector(ref)
        try:
            actual = self._page.text_content(ref)
            assert expected_text in actual, f"期望包含 '{expected_text}', 实际为 '{actual}'"
            logger.info(f"  ✅ 断言通过: [{desc}] 包含 '{expected_text}'")
            self.take_screenshot(f"assert_{desc}", "PASS")
        except AssertionError as e:
            self.take_screenshot(f"assert_{desc}", "FAIL")
            logger.error(f"  ❌ 断言失败: {e}")
            raise

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_fixed(1),
        retry=retry_if_exception_type(Exception),
        before_sleep=lambda retry_state: logger.warning(
            f"🔄 重试 #{retry_state.attempt_number}: {retry_state.outcome.exception()}"
        ),
    )
    def assert_page_contains_text(self, text: str, description: str = ""):
        """
        断言页面的 body 中包含指定文本。

        参数:
            text:        要检查的文本
            description: 描述（用于日志）
        """
        desc = description or f"页面包含'{text[:20]}...'"
        logger.info(f"🔍  CHECK: 断言 {desc}")
        self.wait_for_text(text)
        try:
            body = self._page.text_content("body")
            assert text in body, f"期望页面包含 '{text}', 未找到"
            logger.info(f"  ✅ 断言通过: 页面包含 '{text[:30]}...'")
            self.take_screenshot(f"assert_page_{text[:15]}", "PASS")
        except AssertionError as e:
            self.take_screenshot(f"assert_page_{text[:15]}", "FAIL")
            logger.error(f"  ❌ 断言失败: {e}")
            raise

    # ── 页面导航 ───────────────────────────────────────────────────────────────

    def navigate(self, url: str):
        """
        导航到指定 URL，等待网络空闲后返回。

        参数:
            url: 目标 URL
        """
        logger.info(f"🌐  STEP: 打开 {url}")
        try:
            self._page.goto(url, wait_until="networkidle")
            logger.info(f"  ✅ 页面加载完成")
        except Exception as e:
            self.take_screenshot("navigate", "FAIL")
            raise RuntimeError(f"打开 {url} 失败: {e}")

    # ── Iframe 处理 ─────────────────────────────────────────────────────────────

    def enter_iframe(self, frame_ref: str):
        """
        切换到 iframe 上下文。

        参数:
            frame_ref: iframe 的引用（name, id, URL 或选择器）

        返回:
            iframe 内的 page 对象（后续操作在该对象上进行）
        """
        logger.info(f"📦  STEP: 切换到 iframe: {frame_ref}")
        try:
            frame = self._page.frame(frame_ref)
            if not frame:
                frame = self._page.frame_locator(frame_ref)
            logger.info(f"  ✅ 切换到 iframe 成功")
            return frame
        except Exception as e:
            logger.error(f"切换到 iframe 失败: {e}")
            raise
'''


# ════════════════════════════════════════════════════════════════════════════════
# 2. conftest.py 模板
# ════════════════════════════════════════════════════════════════════════════════

CONFTEST_TPL = '''"""
pytest conftest.py — Fixtures, hooks, environment check, and report configuration.

Auto-generated by UI Automation Script Generation Agent.

功能:
  - pytest_configure: 启动时检查环境（Python/pytest/agent-browser 版本）
  - pytest_html_report_title: 设置报告标题
  - pytest_runtest_makereport: 失败时自动截图并嵌入 HTML 报告
  - browser_context fixture: 浏览器上下文（支持 --browser 参数切换）
  - config_data fixture: 从 config/*.yaml 加载配置
"""
import os
import sys
import json
import time
from pathlib import Path
from datetime import datetime

import pytest
from loguru import logger


# ════════════════════════════════════════════════════════════════════════════════
# 环境检查 — 在测试收集阶段自动运行
# ════════════════════════════════════════════════════════════════════════════════

def pytest_configure(config):
    """pytest 配置钩子：测试收集前执行环境检查。"""
    logger.info("=" * 60)
    logger.info("🔍 环境检查...")
    logger.info(f"  Python:   {sys.version}")
    logger.info(f"  pytest:   {pytest.__version__}")

    # 检查 pytest 版本（需 >= 7.0）
    from packaging import version
    if version.parse(pytest.__version__) < version.parse("7.0"):
        logger.warning("  ⚠️  pytest >= 7.0 推荐, 当前: {}", pytest.__version__)

    # 检查 agent-browser 可用性
    try:
        import agent_browser
        logger.info(f"  agent-browser: {agent_browser.__version__}")
    except ImportError:
        try:
            from shutil import which
            ab_path = which("agent-browser")
            if ab_path:
                logger.info(f"  agent-browser CLI: {ab_path}")
            else:
                logger.warning("  ⚠️  agent-browser 未安装，请执行: pip install agent-browser")
        except Exception:
            logger.warning("  ⚠️  agent-browser 未检测到")

    # 检查 tenacity
    try:
        import tenacity
        logger.info(f"  tenacity:  {tenacity.__version__}")
    except ImportError:
        logger.warning("  ⚠️  tenacity 未安装")

    # 检查 loguru
    try:
        import loguru
        logger.info(f"  loguru:    {loguru.__version__}")
    except ImportError:
        logger.warning("  ⚠️  loguru 未安装")

    logger.info("=" * 60)

    # 注册测试标记
    config.addinivalue_line("markers", "smoke: 冒烟测试")
    config.addinivalue_line("markers", "regression: 回归测试")


def pytest_html_report_title(report):
    """设置 HTML 报告标题。"""
    report.title = "UI自动化测试报告"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """
    测试钩子：测试失败时自动截图并嵌入 HTML 报告。

    利用 PageBase.take_screenshot() 方法截图，
    然后将截图通过 pytest_html.extras.image() 嵌入报告。
    """
    outcome = yield
    report = outcome.get_result()

    if report.when == "call" and report.failed:
        # 如果 page 对象存在，截图并附加到报告
        page_obj = getattr(item, "_page_obj", None)
        if page_obj:
            try:
                screenshot_path = page_obj.take_screenshot(item.name, "FAIL")
                if hasattr(report, "extra"):
                    report.extra = getattr(report, "extra", [])
                from pytest_html import extras
                report.extra.append(extras.image(screenshot_path))
                report.extra.append(extras.text(f"失败时间: {datetime.now().isoformat()}"))
            except Exception:
                pass


# ════════════════════════════════════════════════════════════════════════════════
# Fixture 定义
# ════════════════════════════════════════════════════════════════════════════════

@pytest.fixture(scope="session")
def browser_context(request):
    """
    浏览器上下文（session 级）—— 所有测试用例共享一个浏览器实例。

    支持 --browser 参数切换浏览器：
      pytest --browser firefox tests/
      pytest --browser webkit  tests/
    """
    from agent_browser import BrowserAgent
    browser_name = request.config.getoption("--browser", default="chromium")
    headless = request.config.getoption("--headless", default=True)

    logger.info(f"🚀 启动浏览器: {browser_name}, headless={headless}")
    agent = BrowserAgent(browser=browser_name, headless=headless)
    yield agent
    agent.close()
    logger.info("🏁 浏览器已关闭")


@pytest.fixture
def page(browser_context):
    """每个测试用例打开一个新的标签页。"""
    page = browser_context.new_page()
    yield page


@pytest.fixture
def base_url(config_data):
    """从配置中读取 base_url。"""
    return config_data.get("urls", {}).get("base_url", "")


@pytest.fixture(scope="session")
def config_data():
    """
    从 config/*.yaml 加载配置数据（session 级）。

    配置目录为当前工作目录下的 config/ 子目录。
    """
    config_dir = Path("config")
    data = {"accounts": {}, "urls": {}, "settings": {}}

    if config_dir.exists():
        import yaml
        for fname in ["accounts.yaml", "urls.yaml", "settings.yaml"]:
            fpath = config_dir / fname
            if fpath.exists():
                with open(fpath, "r", encoding="utf-8") as f:
                    data[fname.replace(".yaml", "")] = yaml.safe_load(f) or {}

    return data


@pytest.fixture(autouse=True)
def _test_logger(request):
    """自动 fixture：在每个测试用例开始/结束时打日志。"""
    logger.info(f"")
    logger.info(f"{'='*60}")
    logger.info(f"🧪 测试开始: {request.node.name}")
    logger.info(f"{'='*60}")
    yield
    logger.info(f"🏁 测试结束: {request.node.name}")
    logger.info(f"{'='*60}")


# ════════════════════════════════════════════════════════════════════════════════
# CLI 选项
# ════════════════════════════════════════════════════════════════════════════════

def pytest_addoption(parser):
    """注册自定义命令行参数。"""
    parser.addoption(
        "--browser",
        action="store",
        default="chromium",
        choices=["chromium", "firefox", "webkit"],
        help="Browser to run tests on (default: chromium)",
    )
    parser.addoption(
        "--headless",
        action="store_true",
        default=True,
        help="Run in headless mode",
    )
    parser.addoption(
        "--no-headless",
        action="store_false",
        dest="headless",
        help="Run with visible browser",
    )
'''


# ════════════════════════════════════════════════════════════════════════════════
# 3. check_env.py 模板 — 环境版本扫描
# ════════════════════════════════════════════════════════════════════════════════

CHECK_ENV_TPL = '''"""
Environment Check Script — 运行测试前检查所有依赖版本。

Usage:
    python check_env.py           # 检查并提示
    python check_env.py --strict  # 严格模式：任何失败都返回非零退出码
"""
import sys
import importlib
import subprocess
from pathlib import Path
from packaging.version import Version


# 各依赖的最低版本要求
REQUIREMENTS = {
    "python": (3, 8),
    "pytest": "7.0",
    "tenacity": "8.0",
    "loguru": "0.7",
    "pyyaml": "6.0",
    "pytest_html": "4.0",
    "agent_browser": None,  # 可选依赖，不设最低版本
}


def check_python():
    """检查 Python 版本。"""
    v = sys.version_info
    ok = v >= REQUIREMENTS["python"]
    status = "✅" if ok else "❌"
    print(f"  {status} Python {v.major}.{v.minor}.{v.micro} "
          f"{'(OK)' if ok else f'(need >= {REQUIREMENTS[\"python\"][0]}.{REQUIREMENTS[\"python\"][1]})'}")
    return ok


def check_module(name, min_version):
    """
    检查单个 Python 包的版本。

    参数:
        name:        包名（如 "pytest-html"）
        min_version: 最低版本（如 "4.0"），None 表示可选
    """
    try:
        # 处理带 "-" 的包名（如 pytest-html → pytest_html）
        mod = importlib.import_module(name.replace("-", "_").replace(".", ""))
        if name == "pytest-html":
            mod = importlib.import_module("pytest_html")
        ver = getattr(mod, "__version__", "unknown")

        # agent-browser 特殊处理：可能只有 CLI 没有 Python 包
        if name == "agent_browser":
            try:
                from shutil import which
                ab = which("agent-browser")
                if ab:
                    ver = subprocess.check_output([ab, "--version"]).decode().strip()
            except Exception:
                pass
    except (ImportError, AttributeError):
        ver = None

    if ver is None:
        print(f"  ⚠️   {name} ❌ 未安装 (推荐 >= {min_version})")
        return False if min_version else None

    ok = True
    if min_version and ver != "unknown":
        try:
            ok = Version(str(ver)) >= Version(min_version)
        except Exception:
            ok = True

    status = "✅" if ok else "⚠️ "
    need_str = f"(need >= {min_version})" if min_version else ""
    print(f"  {status} {name} {ver} {need_str if not ok else ''}")
    return ok


def main():
    """主入口。"""
    strict = "--strict" in sys.argv
    failed = False

    print("=" * 50)
    print("🔍 环境版本检查")
    print("=" * 50)

    print("\\n[Python]")
    if not check_python():
        failed = True

    print("\\n[依赖包]")
    for name, min_ver in REQUIREMENTS.items():
        if name == "python":
            continue
        result = check_module(name, min_ver)
        if result is False:
            failed = True

    print("\\n" + "=" * 50)
    if failed:
        print("❌ 部分检查未通过，请安装/升级依赖后重试")
        if strict:
            sys.exit(1)
    else:
        print("✅ 所有依赖检查通过")
    print("=" * 50)


if __name__ == "__main__":
    main()
'''


# ════════════════════════════════════════════════════════════════════════════════
# 4. 页面类模板
# ════════════════════════════════════════════════════════════════════════════════

PAGE_CLASS_TPL = '''"""
{page_name} — Page Object Class

Auto-generated by UI Automation Script Generation Agent.

本类继承自 PageBase，封装了 {page_name} 的所有业务操作。
测试脚本通过调用本类的方法来完成测试，不直接操作浏览器元素。
"""
from typing import Optional
from pages.base_page import PageBase
from loguru import logger


class {page_name}(PageBase):
    """
    {description}

    使用方式:
        page = UserPage(browser_page, config)
        page.click_add()
        page.fill_username("test_user")
        page.click_save()
        page.assert_success_toast()
    """

    # ── 元素选择器（来自页面快照 refs）─────────────────────────────────────
{element_refs}

    def __init__(self, page, config: Optional[dict] = None):
        super().__init__(page, config)
{init_extra}

{methods}
'''


# ════════════════════════════════════════════════════════════════════════════════
# 5. 测试用例模板
# ════════════════════════════════════════════════════════════════════════════════

TEST_CASE_TPL = '''"""
Test: {test_title}

Auto-generated by UI Automation Script Generation Agent.

本文件由代码生成器自动生成，包含完整的测试用例。
测试脚本仅编排业务流程和断言，元素操作和等待逻辑由 Page 类封装。
"""
import pytest
from loguru import logger
from pages.{page_name_import} import {page_name}


@pytest.mark.{marker}
class Test{test_class_name}:
    """{test_title}"""

{fixtures}

{test_method}
'''


# ════════════════════════════════════════════════════════════════════════════════
# 6. requirements.txt 模板
# ════════════════════════════════════════════════════════════════════════════════

REQUIREMENTS_TPL = """# Generated project dependencies
# Install: pip install -r requirements.txt

# 测试框架
pytest>=7.0
pytest-html>=4.0          # HTML 测试报告
pytest-xdist>=3.0         # 并行执行

# 原子操作重试
tenacity>=8.0

# 结构化日志
loguru>=0.7

# 配置解析
pyyaml>=6.0

# 浏览器自动化
agent-browser>=0.5.0

# 工具
packaging>=23.0           # 版本号比较
"""


# ════════════════════════════════════════════════════════════════════════════════
# 代码生成器 — CodeGenerator
# ════════════════════════════════════════════════════════════════════════════════

class CodeGenerator:
    """
    代码生成器 — 将建模结果渲染为完整的 Python 项目文件。

    使用纯 Python 字符串格式化（无外部模板引擎依赖），
    将模板中的占位符替换为实际内容。

    使用示例:
        generator = CodeGenerator(model_result, test_case, config)
        files = generator.generate_all("output_dir")
        generator.write_all("output_dir")
    """

    def __init__(self, model: ModelResult, test_case: TestCase, config: ConfigBundle):
        """
        初始化代码生成器。

        参数:
            model:     建模结果（页面类 + 方法）
            test_case: 测试用例
            config:    配置包
        """
        self.model = model
        self.test_case = test_case
        self.config = config
        self._generated_files: List[str] = []

    # ── 生成全部文件 ────────────────────────────────────────────────────────────

    def generate_all(self, output_dir: str = "generated_project") -> Dict[str, str]:
        """
        生成所有项目文件的内容（不写入磁盘）。

        返回:
            {相对路径: 源代码} 的字典
        """
        files = {}
        base = Path(output_dir)

        # 1. requirements.txt
        files["requirements.txt"] = REQUIREMENTS_TPL

        # 2. check_env.py — 环境版本扫描脚本
        files["check_env.py"] = CHECK_ENV_TPL

        # 3. conftest.py — pytest 配置
        files["conftest.py"] = self._render_conftest()

        # 4. pages/base_page.py — 基础页面类
        files["pages/base_page.py"] = self._render_base_page()

        # 5. pages/*_page.py — 每个页面一个类
        for page_class in self.model.page_classes:
            rel_path = f"pages/{page_class.file_name}"
            files[rel_path] = self._render_page_class(page_class)

        # 6. tests/test_main.py — 主测试文件
        if self.model.main_page:
            files["tests/test_main.py"] = self._render_test_case()

        # 7. 配置文件副本（来自用户输入）
        files["config/accounts.yaml"] = "# 请在此填写测试账号\\n# username: your_account\\n# password: your_password\\n"
        files["config/urls.yaml"] = f"login_url: {self._detect_login_url()}\\nbase_url: {self._detect_base_url()}\\n"
        files["config/settings.yaml"] = f"browser: {self.config.browser}\\ntimeout: {self.config.timeout}\\nheadless: {self.config.headless}\\n"

        # 8. .gitignore
        files[".gitignore"] = "reports/\\n__pycache__/\\n*.pyc\\n.env\\n"

        self._generated_files = list(files.keys())
        return files

    def write_all(self, output_dir: str = "generated_project") -> Path:
        """
        生成所有文件并写入磁盘。

        参数:
            output_dir: 输出目录路径

        返回:
            输出目录的绝对路径
        """
        base = Path(output_dir)
        files = self.generate_all(output_dir)

        # 逐文件写入
        for rel_path, source in files.items():
            fpath = base / rel_path
            fpath.parent.mkdir(parents=True, exist_ok=True)
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(source)

        return base.resolve()

    # ── 模板渲染方法 ─────────────────────────────────────────────────────────

    def _render_conftest(self) -> str:
        """渲染 conftest.py（无变量替换）。"""
        return CONFTEST_TPL

    def _render_base_page(self) -> str:
        """
        渲染 base_page.py。

        唯一需要替换的变量是 {{ timeout }}（见模板中的 timeout 配置值）。
        """
        return BASE_PAGE_TPL.replace("{{ timeout }}", str(self.config.timeout))

    def _render_page_class(self, page_class: PageClass) -> str:
        """
        渲染一个页面类文件。

        参数:
            page_class: 页面类模型

        返回:
            完整的 Python 源码
        """
        # 生成元素引用列表（每个 ref 一行注释 + 一行变量定义）
        ref_lines = []
        for el in page_class.elements:
            ref_lines.append(f"    # {el.name or el.ref_id} ({el.role})")
            ref_lines.append(f"    _ref_{el.python_var} = {repr(el.ref_id)}")
        element_refs_str = '\n'.join(ref_lines)

        # init 额外内容（目前为空，预留扩展）
        init_extra = ""

        # 渲染所有方法
        method_strs = []
        for method in page_class.methods:
            method_strs.append(self._render_method(method, page_class))
        methods_str = '\n\n'.join(method_strs)

        return PAGE_CLASS_TPL.format(
            page_name=page_class.name,
            description=page_class.description,
            element_refs=element_refs_str,
            init_extra=init_extra,
            methods=methods_str,
        )

    def _find_ref_var(self, page_class: PageClass, method: PageMethod) -> str:
        """
        查找方法对应的元素引用变量名。

        在页面类中查找 ref_id 匹配的元素，返回对应的 _ref_xxx 变量名。

        参数:
            page_class: 页面类
            method:     方法

        返回:
            变量名（如 "self._ref_e1"）或 ref_id 的字面量
        """
        for el in page_class.elements:
            if el.ref_id == method.ref_id:
                return f"self._ref_{el.python_var}"
            if el.name and (el.name == method.target_name or method.target_name in el.name):
                return f"self._ref_{el.python_var}"
        return repr(method.ref_id)

    def _render_method(self, method: PageMethod, page_class: PageClass) -> str:
        """
        渲染单个方法体的代码。

        根据 action_type 生成不同的方法体：
          - click:   self.click(ref, desc)
          - fill:    self.fill(ref, text, desc)
          - select:  self.select(ref, text, desc)
          - assert:  self.assert_text(ref, text, desc)
          - wait:    self.wait_for_selector(ref, desc)

        参数:
            method:     方法模型
            page_class: 所属页面类

        返回:
            方法体的 Python 代码字符串
        """
        lines = []
        lines.append(f"    # ── {method.description or method.name} ─────────────────────")
        lines.append(f"    def {method.name}(self" + (", text: str = ''" if method.has_value_param else "") + "):")
        lines.append(f'        """{method.description or method.name}"""')
        lines.append(f'        logger.info(f"  ▶️  {method.description or method.name}")')

        ref_var = self._find_ref_var(page_class, method)

        # 根据操作类型生成不同的方法体
        if method.action_type == "click":
            lines.append(f'        self.click({ref_var}, "{method.target_name}")')
        elif method.action_type == "fill":
            lines.append(f'        self.fill({ref_var}, text, "{method.target_name}")')
        elif method.action_type == "select":
            lines.append(f'        self.select({ref_var}, text, "{method.target_name}")')
        elif method.action_type == "assert" and method.ref_id:
            lines.append(f'        self.assert_text({ref_var}, text, "{method.target_name}")')
        elif method.action_type == "assert":
            lines.append(f'        self.assert_page_contains_text(text, "{method.description}")')
        elif method.action_type == "wait":
            lines.append(f'        self.wait_for_selector({ref_var}, "{method.target_name}")')
        else:
            # 未知操作类型，生成 TODO 占位
            lines.append(f'        # TODO: implement {method.action_type} for {method.target_name}')
            lines.append(f'        pass')

        # 如果是 toast 断言方法，额外添加等待和断言
        if method.name == "assert_success_toast":
            lines.append(f'        self.wait_for_text("成功")')
            lines.append(f'        self.assert_page_contains_text("成功", "操作成功提示")')

        return '\n'.join(lines)

    def _render_test_case(self) -> str:
        """
        渲染测试用例文件。

        生成内容：
          - 测试类定义
          - setup fixture（初始化 Page 对象）
          - test_main_scenario 方法（编排步骤 + 断言）

        返回:
            测试用例的 Python 代码
        """
        main_page = self.model.main_page
        if not main_page:
            return "# No test case generated — no page model available"

        # 确定测试标记（smoke/regression）
        tags = self.test_case.tags
        marker = "smoke" if any(t in tags for t in ["smoke", "冒烟", "P0"]) else "regression"

        # 测试类名（从用例标题提取）
        title_clean = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fff]', '', self.test_case.title)
        class_name = title_clean[:30] if title_clean else "AutoTestCase"

        # ── 生成 setup fixture ──────────────────────────────────────────────
        fixtures_str = ""
        fixtures_str += "    @pytest.fixture(autouse=True)\n"
        fixtures_str += f"    def setup_page(self, page, config_data):\n"
        fixtures_str += f'        """初始化页面对象并导航到目标页面。"""\n'
        fixtures_str += f"        self.page = {main_page.name}(page, config_data)\n"
        login_url = self._detect_login_url()
        if login_url:
            fixtures_str += f'        self.page.navigate("{login_url}")\n'

        # ── 生成测试方法 ────────────────────────────────────────────────────
        test_lines = []
        test_lines.append("    def test_main_scenario(self):")
        test_lines.append(f'        """{self.test_case.title}"""')

        # 前置条件注释
        if self.test_case.precondition:
            test_lines.append(f'        # 前置条件: {self.test_case.precondition}')

        # 生成步骤调用
        for step in self.test_case.steps:
            if step.is_assertion:
                # 断言步骤
                test_lines.append(f'        # 验证: {step.description}')
                test_lines.append(f'        self.page.assert_page_contains_text("{self.test_case.expected}")')
            else:
                # 操作步骤 — 查找对应的方法并调用
                method = self._find_method_for_step(step)
                if method:
                    if method.has_value_param:
                        val = step.value or step.target
                        test_lines.append(f'        self.page.{method.name}("{val}")  # {step.description}')
                    else:
                        test_lines.append(f'        self.page.{method.name}()  # {step.description}')
                else:
                    test_lines.append(f'        # TODO: 未映射步骤 — {step.description}')

        # 最终断言
        if self.test_case.expected:
            test_lines.append(f'        # === 最终断言 ===')
            test_lines.append(f'        self.page.assert_page_contains_text("{self.test_case.expected}")')

        test_method = '\n'.join(test_lines)

        return TEST_CASE_TPL.format(
            test_title=self.test_case.title,
            page_file=main_page.file_name,
            page_name_import=main_page.file_name.replace('.py', ''),
            page_name=main_page.name,
            marker=marker,
            test_class_name=class_name,
            fixtures=fixtures_str,
            test_method=test_method,
        )

    def _find_method_for_step(self, step: Step) -> Optional[PageMethod]:
        """
        根据测试步骤查找对应的 Page 方法。

        通过方法名的前缀和 target 名称进行匹配。

        参数:
            step: 测试步骤

        返回:
            匹配到的 PageMethod，未找到返回 None
        """
        for page_class in self.model.page_classes:
            for method in page_class.methods:
                if method.name.startswith(step.action) and (
                    step.target.lower() in method.target_name.lower()
                    or method.target_name.lower() in step.target.lower()
                ):
                    return method
        return None

    def _detect_login_url(self) -> str:
        """从配置中获取登录 URL。"""
        return self.config.urls.get("login_url", "")

    def _detect_base_url(self) -> str:
        """从配置中获取基础 URL。"""
        return self.config.urls.get("base_url", "")


# ════════════════════════════════════════════════════════════════════════════════
# 一键生成入口 — generate_project()
# ════════════════════════════════════════════════════════════════════════════════

def generate_project(
    test_case_text: str,
    page_snapshot_data: Any,
    config_data: Optional[Dict] = None,
    output_dir: str = "generated_project",
) -> Dict[str, Any]:
    """
    一键总入口：解析 → 校验 → 建模 → 生成 → 写入。

    这是 Agent 对外暴露的核心函数，被 agent.py 调用。

    流程:
      1. MasterParser.parse_all()      — 解析所有输入
      2. ConfigValidator.validate_*()  — 校验配置格式
      3. PageModeler.model()           — 建模 Page Object
      4. DataFaker.render()            — 渲染动态数据
      5. CodeGenerator.write_all()     — 生成并写入项目文件

    参数:
        test_case_text:     测试用例 Markdown 文本
        page_snapshot_data: 页面快照 JSON 数据
        config_data:        配置字典（可选）
        output_dir:         输出目录（默认: generated_project）

    返回:
        {
            "output_dir":  输出目录路径,
            "files":       生成的文件列表,
            "warnings":    警告列表,
            "validation":  校验结果,
            "summary":     摘要文本,
        }
    """
    from .parser import MasterParser
    from .modeler import PageModeler
    from .validator import ConfigValidator, DataFaker

    # ── 1. 解析 ──────────────────────────────────────────────────────────────
    parse_result = MasterParser.parse_all(test_case_text, page_snapshot_data, config_data)

    # ── 2. 校验 ──────────────────────────────────────────────────────────────
    config_result = ConfigValidator.validate_settings(parse_result.config.settings)
    snapshot_result = ConfigValidator.validate_page_snapshot(page_snapshot_data)
    tc_result = ConfigValidator.validate_test_case(test_case_text)

    # ── 3. 建模 ──────────────────────────────────────────────────────────────
    modeler = PageModeler(parse_result)
    model_result = modeler.model()

    # ── 4. 动态数据渲染 ──────────────────────────────────────────────────────
    faker = DataFaker()
    for step in parse_result.test_case.steps:
        if step.dynamic_placeholders:
            step.value = faker.render(step.value or step.target)
    if parse_result.test_case.expected:
        parse_result.test_case.expected = faker.render(parse_result.test_case.expected)

    # ── 5. 生成代码 ──────────────────────────────────────────────────────────
    generator = CodeGenerator(model_result, parse_result.test_case, parse_result.config)
    output_path = generator.write_all(output_dir)

    # ── 6. 收集警告 ──────────────────────────────────────────────────────────
    all_warnings = []
    all_warnings.extend(parse_result.warnings)
    all_warnings.extend(config_result.warnings)
    all_warnings.extend(snapshot_result.warnings)
    all_warnings.extend(tc_result.warnings)
    all_warnings.extend(model_result.warnings)

    return {
        "output_dir": str(output_path),
        "files": generator._generated_files,
        "warnings": all_warnings,
        "validation": {
            "config_ok": config_result.is_valid,
            "snapshot_ok": snapshot_result.is_valid,
            "test_case_ok": tc_result.is_valid,
        },
        "summary": (
            f"✅ 项目已生成到 {output_path}\\n"
            f"   - 页面类: {len(model_result.page_classes)} 个\\n"
            f"   - 用例: {parse_result.test_case.title}\\n"
            f"   - 步骤: {len(parse_result.test_case.steps)} 步\\n"
            f"   - 警告: {len(all_warnings)} 条"
        ),
    }
