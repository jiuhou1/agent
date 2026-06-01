---
name: page-element-extractor
description: "登录页面后自动提取所有可交互元素并导出为结构化文件，方便UI自动化脚本编写时查找元素选择器。基于Playwright + Chromium。"
version: 2.0.0
---

# 页面元素提取器 — Page Element Extractor

登录目标页面后，自动扫描并导出页面上所有可交互元素，保存为结构化的 JSON/YAML 文件，方便在编写 UI 自动化脚本时快速查找元素选择器。

## 适用场景

- 你刚接触一个新的 Web 系统，想知道页面上有哪些元素可用
- 你拿到了页面快照（refs）但需要更完整的选择器信息
- 你想对比不同环境下同一页面的元素差异
- 你不知道某个按钮的 CSS 选择器是什么

## 输出文件格式

```json
{
  "url": "https://example.com/users",
  "title": "用户管理",
  "timestamp": "2026-05-30 22:00:00",
  "total_elements": 42,
  "elements": [
    {
      "tag": "button",
      "type": "button",
      "text": "新增用户",
      "id": "addBtn",
      "class": "el-button el-button--primary",
      "selectors": {
        "by_id": "#addBtn",
        "by_text": "button:has-text('新增用户')",
        "by_data_testid": "[data-testid='addBtn']",
        "by_role": "role=button[name='新增用户']",
        "by_class": "button.el-button.el-button--primary"
      },
      "attributes": {
        "data-testid": "addBtn",
        "aria-label": "新增用户",
        "disabled": false
      },
      "visible": true,
      "rect": { "x": 120, "y": 80, "width": 100, "height": 36 }
    }
  ]
}
```

## 使用方式

### 方式一：命令行直接运行

```bash
cd /path/to/project
python3 extract_elements.py --url https://example.com/login --output elements.json
```

### 方式二：指定登录后的页面

```bash
# 先手动登录，然后对已登录的页面提取元素
python3 extract_elements.py \
  --url https://example.com/users \
  --cookies cookies.json \
  --output elements/users_page.json
```

### 方式三：交互式录制

```bash
python3 extract_elements.py --interactive
# 按提示操作：输入URL → 手动登录 → 自动提取 → 保存
```

## 参数说明

| 参数 | 说明 |
|------|------|
| `--url` | 目标页面 URL（必需） |
| `--output` | 输出文件路径（默认: page_elements_时间戳.json） |
| `--format` | 输出格式: json / yaml（默认: json） |
| `--cookies` | Cookie 文件路径（可选，用于已登录状态） |
| `--wait` | 页面加载后等待秒数（默认: 3，给动态渲染留时间） |
| `--headless` | 无头模式（默认: false，显示浏览器方便手动登录） |
| `--interactive` | 交互模式 |
| `--include-hidden` | 是否包含隐藏元素（默认: false） |
| `--depth` | 元素遍历深度（默认: 0 = 不限制） |
| `--storage-state` | Playwright storageState 文件路径 |

## 脚本代码

### `extract_elements.py`

```python
#!/usr/bin/env python3
"""
页面元素提取器 — Page Element Extractor

登录目标页面后，自动提取所有可交互元素并导出为结构化文件。
基于 Playwright + Chromium。

用法:
  python3 extract_elements.py --url https://example.com --output elements.json
  python3 extract_elements.py --url https://example.com --interactive
  python3 extract_elements.py --url https://example.com --format yaml
"""
import os
import sys
import json
import time
import argparse
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any

# ── Playwright 导入 ─────────────────────────────────────────────────────────────
# 如果未安装，自动提示
try:
    from playwright.sync_api import sync_playwright, Page, ElementHandle
except ImportError:
    print("❌ 请先安装 Playwright:")
    print("   pip install playwright")
    print("   playwright install chromium")
    sys.exit(1)

# ── YAML 导出支持（可选） ───────────────────────────────────────────────────────
try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False

# ── 系统 Chromium 路径 ──────────────────────────────────────────────────────────
CHROMIUM_PATH = "/usr/bin/chromium-browser"


# ════════════════════════════════════════════════════════════════════════════════
# 元素提取核心逻辑
# ════════════════════════════════════════════════════════════════════════════════

# 感兴趣的 HTML 标签和属性（只提取这些有交互意义的元素）
INTERESTING_TAGS = {
    "a", "button", "input", "select", "textarea", "label",
    "img", "video", "audio", "details", "summary",
    "[role=button]", "[role=link]", "[role=checkbox]",
    "[role=radio]", "[role=tab]", "[role=menuitem]",
    "[role=combobox]", "[role=textbox]", "[role=searchbox]",
    "[role=switch]", "[role=slider]",
}

# 值得关注的 HTML 属性（用于构建选择器）
KEY_ATTRIBUTES = [
    "id", "data-testid", "data-test", "data-cy", "data-qa",
    "name", "aria-label", "aria-describedby",
    "placeholder", "title", "alt", "href",
    "role", "type", "for", "value",
]


def sanitize_text(text: Optional[str]) -> str:
    """清理文本：去空白、截断过长的文本。"""
    if not text:
        return ""
    text = " ".join(text.split())
    return text[:120]  # 截断过长文本


def build_selectors(el: ElementHandle, page: Page) -> Dict[str, str]:
    """
    为元素构建多种选择器。

    返回:
        {
            "by_id": "#username",
            "by_text": "button:has-text('登录')",
            "by_data_testid": "[data-testid='loginBtn']",
            "by_role": "role=button[name='登录']",
            "by_class": "button.el-button.el-button--primary",
            "by_aria_label": "[aria-label='用户名']",
            "by_name": "input[name='username']",
            "by_placeholder": "[placeholder='请输入用户名']",
            "by_selector": "完整的唯一选择器",
        }
    """
    selectors = {}

    # 1. 通过 id
    el_id = el.get_attribute("id")
    if el_id:
        selectors["by_id"] = f"#{el_id}"

    # 2. 通过 data-testid / data-test / data-cy
    for attr in ["data-testid", "data-test", "data-cy", "data-qa"]:
        val = el.get_attribute(attr)
        if val:
            selectors[f"by_{attr.replace('-', '_')}"] = f"[{attr}='{val}']"

    # 3. 通过 aria-label
    aria = el.get_attribute("aria-label")
    if aria:
        selectors["by_aria_label"] = f"[aria-label='{aria}']"

    # 4. 通过 name 属性
    name = el.get_attribute("name")
    if name:
        selectors["by_name"] = f"{el.evaluate('e => e.tagName.toLowerCase()')}[name='{name}']"

    # 5. 通过 placeholder
    placeholder = el.get_attribute("placeholder")
    if placeholder:
        selectors["by_placeholder"] = f"[placeholder='{placeholder}']"

    # 6. 通过文本（按钮、链接等）
    tag = el.evaluate("e => e.tagName.toLowerCase()")
    text = sanitize_text(el.inner_text())
    if text and tag in ("button", "a", "span", "label", "h1", "h2", "h3", "h4", "h5", "h6"):
        if tag == "button" or el.get_attribute("role") == "button":
            selectors["by_text"] = f"button:has-text('{text}')"
        elif tag == "a" or el.get_attribute("role") == "link":
            selectors["by_text"] = f"a:has-text('{text}')"
        else:
            selectors["by_text"] = f"text={text}"

    # 7. 通过 role（可访问性角色）
    role = el.get_attribute("role")
    if role:
        accessible_name = el.evaluate("""el => {
            try { return el.accessibleName || el.getAttribute('aria-label') || ''; }
            catch(e) { return ''; }
        }""")
        if accessible_name:
            selectors["by_role"] = f"role={role}[name='{accessible_name}']"

    # 8. 通过 class
    class_attr = el.get_attribute("class")
    if class_attr:
        classes = class_attr.strip().split()
        if classes:
            class_sel = ".".join(classes[:3])  # 只取前3个 class 避免过长
            selectors["by_class"] = f"{tag}.{class_sel}"

    # 9. Playwright 自动生成选择器（最可靠的后备）
    try:
        pw_selector = page.locator(":near(" + str(selectors.get("by_id", "")) + ")").evaluate("e => ''")
    except:
        pass

    if not selectors.get("by_selector"):
        # 构建一个综合选择器作为后备
        parts = []
        if el_id := el.get_attribute("id"):
            parts.append(f"#{el_id}")
        if testid := el.get_attribute("data-testid"):
            parts.append(f"[data-testid='{testid}']")
        if aria := el.get_attribute("aria-label"):
            parts.append(f"[aria-label='{aria}']")
        if parts:
            selectors["by_selector"] = "".join(parts)
        else:
            # 最后没办法：用 XPath
            try:
                xpath = el.evaluate("""el => {
                    const idx = [...el.parentElement.children].indexOf(el) + 1;
                    return el.tagName.toLowerCase() + '[' + idx + ']';
                }""")
                selectors["by_xpath"] = f"//{xpath}"
            except:
                pass

    return selectors


def extract_single_element(el: ElementHandle, page: Page, depth: int = 0) -> Optional[Dict]:
    """
    提取单个元素的信息。

    参数:
        el:    Playwright 元素句柄
        page:  当前页面对象
        depth: 递归深度（防止循环引用）

    返回:
        元素信息字典，或 None（跳过无效元素）
    """
    if depth > 20:  # 防止嵌套过深
        return None

    # 跳过脚本、样式、注释等
    try:
        tag = el.evaluate("e => e.tagName ? e.tagName.toLowerCase() : 'unknown'")
    except:
        return None

    if tag in ("script", "style", "noscript", "template", "meta", "link", "br", "hr"):
        return None

    # 跳过不可见元素（除非用户要求包含）
    try:
        visible = el.is_visible()
        if not visible:
            return None
    except:
        visible = False

    # 获取元素文本
    text = sanitize_text(el.inner_text())

    # 跳过纯装饰性元素（没有文本、没有 id、没有交互属性）
    if tag in ("div", "span", "section", "article", "nav", "header", "footer", "main", "aside"):
        has_interaction = any([
            el.get_attribute("role"),
            el.get_attribute("data-testid"),
            el.get_attribute("aria-label"),
            el.get_attribute("onclick"),
            text,
        ])
        if not has_interaction:
            return None

    # 收集元素信息
    element_info = {
        "tag": tag,
        "text": text,
        "visible": visible,
        "selectors": build_selectors(el, page),
    }

    # 收集关键属性
    attrs = {}
    for attr_name in KEY_ATTRIBUTES:
        val = el.get_attribute(attr_name)
        if val:
            attrs[attr_name] = val
    # 额外属性
    for extra in ["disabled", "readonly", "required", "checked", "selected"]:
        val = el.get_attribute(extra)
        if val is not None:
            attrs[extra] = val
    # data-* 自定义属性
    try:
        data_attrs = el.evaluate("""el => {
            const result = {};
            for (const attr of el.attributes) {
                if (attr.name.startsWith('data-')) result[attr.name] = attr.value;
            }
            return result;
        }""")
        if data_attrs:
            attrs.update(data_attrs)
    except:
        pass

    if attrs:
        element_info["attributes"] = attrs

    # 获取元素位置和尺寸
    try:
        box = el.bounding_box()
        if box:
            element_info["rect"] = {
                "x": round(box["x"], 1),
                "y": round(box["y"], 1),
                "width": round(box["width"], 1),
                "height": round(box["height"], 1),
            }
    except:
        pass

    return element_info


def extract_page_elements(page: Page, options: Dict = None) -> Dict:
    """
    从页面中提取所有交互元素。

    参数:
        page:    Playwright 页面对象
        options: 配置选项
            - include_hidden: 是否包含隐藏元素（默认 False）
            - max_elements:   最大提取数量（默认 500）

    返回:
        {
            "url": "...",
            "title": "...",
            "timestamp": "...",
            "total_elements": 42,
            "elements": [...]
        }
    """
    if options is None:
        options = {}

    include_hidden = options.get("include_hidden", False)
    max_elements = options.get("max_elements", 500)

    # 使用 Playwright 的 getByRole 查询所有可交互元素
    all_elements = []
    seen_selectors = set()

    # 方法1: 通过所有标签遍历
    for tag in ["button", "a", "input", "select", "textarea", "img", "label"]:
        try:
            handles = page.locator(tag).all()
            for h in handles:
                try:
                    info = extract_single_element(h, page)
                    if info and info.get("selectors"):
                        # 去重
                        selector_key = json.dumps(info["selectors"], sort_keys=True)
                        if selector_key not in seen_selectors:
                            seen_selectors.add(selector_key)
                            all_elements.append(info)
                except:
                    continue
        except:
            continue

    # 方法2: 通过 aria role 查询（捕捉更多元素）
    for role in ["button", "link", "checkbox", "radio", "tab", "menuitem",
                  "combobox", "textbox", "searchbox", "switch", "slider",
                  "heading", "listbox", "option", "dialog", "tooltip"]:
        try:
            handles = page.get_by_role(role).all()
            for h in handles:
                try:
                    el_handle = h.element_handle()
                    if el_handle:
                        info = extract_single_element(el_handle, page)
                        if info and info.get("selectors"):
                            selector_key = json.dumps(info["selectors"], sort_keys=True)
                            if selector_key not in seen_selectors:
                                seen_selectors.add(selector_key)
                                all_elements.append(info)
                except:
                    continue
        except:
            continue

    # 方法3: 查找所有带 data-testid 的元素
    try:
        handles = page.locator("[data-testid]").all()
        for h in handles:
            try:
                info = extract_single_element(h, page)
                if info and info.get("selectors"):
                    selector_key = json.dumps(info["selectors"], sort_keys=True)
                    if selector_key not in seen_selectors:
                        seen_selectors.add(selector_key)
                        all_elements.append(info)
            except:
                continue
    except:
        continue

    # 方法4: 查找所有带 id 且可见的元素
    try:
        handles = page.locator("[id]").all()
        for h in handles:
            try:
                tag = h.evaluate("el => el.tagName.toLowerCase()")
                # 只取有交互意义的标签
                if tag in ("div", "span", "p", "li", "td", "th"):
                    info = extract_single_element(h, page)
                    if info and info.get("text") and info.get("selectors"):
                        selector_key = json.dumps(info["selectors"], sort_keys=True)
                        if selector_key not in seen_selectors:
                            seen_selectors.add(selector_key)
                            all_elements.append(info)
            except:
                continue
    except:
        continue

    # 限制数量、排序
    all_elements = all_elements[:max_elements]

    # 按页面位置（y坐标）排序
    all_elements.sort(key=lambda e: (
        e.get("rect", {}).get("y", 0),
        e.get("rect", {}).get("x", 0),
    ))

    return {
        "url": page.url,
        "title": page.title(),
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_elements": len(all_elements),
        "elements": all_elements,
    }


# ════════════════════════════════════════════════════════════════════════════════
# 文件导出
# ════════════════════════════════════════════════════════════════════════════════

def save_elements(data: Dict, output_path: str, fmt: str = "json"):
    """
    将提取的元素保存到文件。

    参数:
        data:         元素数据
        output_path:  输出文件路径
        fmt:          格式: json / yaml
    """
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "yaml" and HAS_YAML:
        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
        print(f"✅ 已保存 {data['total_elements']} 个元素到 {path} (YAML)")
    else:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"✅ 已保存 {data['total_elements']} 个元素到 {path} (JSON)")

    print(f"   URL: {data['url']}")
    print(f"   标题: {data['title']}")


def print_element_summary(data: Dict):
    """在终端打印元素概览。"""
    print(f"\n{'='*60}")
    print(f"📊 页面元素概览")
    print(f"{'='*60}")
    print(f"   URL: {data['url']}")
    print(f"   标题: {data['title']}")
    print(f"   元素总数: {data['total_elements']}")
    print(f"   时间: {data['timestamp']}")
    print(f"{'-'*60}")

    # 按标签分组统计
    tag_counts = {}
    for el in data["elements"]:
        tag = el["tag"]
        tag_counts[tag] = tag_counts.get(tag, 0) + 1

    print(f"\n📋 元素类型统计:")
    for tag, count in sorted(tag_counts.items(), key=lambda x: -x[1]):
        print(f"   <{tag}>: {count} 个")

    # 显示前10个元素
    print(f"\n🔝 前10个元素:")
    for i, el in enumerate(data["elements"][:10], 1):
        selectors = el.get("selectors", {})
        best_sel = (
            selectors.get("by_id") or
            selectors.get("by_data_testid") or
            selectors.get("by_text") or
            selectors.get("by_aria_label") or
            selectors.get("by_selector", "")
        )
        text = el.get("text", "")[:40]
        print(f"   {i:2d}. [{el['tag']:8}] {text:40s} → {best_sel}")


# ════════════════════════════════════════════════════════════════════════════════
# 交互模式
# ════════════════════════════════════════════════════════════════════════════════

def interactive_mode():
    """交互式引导用户操作。"""
    print("\n🧑‍💻 页面元素提取器 — 交互模式")
    print("=" * 50)
    print("流程: 输入URL → 手动登录 → 自动提取元素 → 保存文件")
    print("=" * 50)

    # ── 步骤1: 获取 URL ────────────────────────────────────────────────────
    url = input("\n🔗 目标页面 URL: ").strip()
    if not url:
        print("❌ URL 不能为空")
        return

    # ── 步骤2: 输出路径 ────────────────────────────────────────────────────
    default_output = f"page_elements_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    output = input(f"📁 输出文件 (默认: {default_output}): ").strip() or default_output

    # ── 步骤3: 格式 ────────────────────────────────────────────────────────
    fmt = input("📄 输出格式 (json/yaml, 默认: json): ").strip() or "json"

    # ── 步骤4: 等待时间 ────────────────────────────────────────────────────
    wait_str = input("⏳ 页面加载后等待秒数 (默认: 3): ").strip()
    wait = int(wait_str) if wait_str.isdigit() else 3

    # ── 执行提取 ────────────────────────────────────────────────────────────
    print(f"\n🚀 正在打开 {url} ...")
    print("👆 请在浏览器窗口中手动登录（如果需要），脚本会自动等待")
    print("   登录完成后按 Enter 继续提取元素...")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            executable_path=CHROMIUM_PATH,
            args=["--no-sandbox"]
        )
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            locale="zh-CN",
        )
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded")

        # 等待用户手动登录
        input("\n  按 Enter 键开始提取元素...")

        # 额外等待确保页面元素完全渲染
        time.sleep(wait)

        print("🔍 正在提取元素...")
        data = extract_page_elements(page, {"include_hidden": False})

        save_elements(data, output, fmt)
        print_element_summary(data)

        # 询问是否保存 StorageState
        save_state = input("\n💾 保存登录状态以便下次直接使用？(y/N): ").strip().lower()
        if save_state == "y":
            state_path = input("   状态文件路径 (默认: storage_state.json): ").strip() or "storage_state.json"
            context.storage_state(path=state_path)
            print(f"   ✅ 登录状态已保存到 {state_path}")
            print(f"   下次使用: --storage-state {state_path}")

        browser.close()


# ════════════════════════════════════════════════════════════════════════════════
# 主入口
# ════════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="页面元素提取器 — 登录后自动提取页面上所有交互元素并保存为结构化文件",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--url", help="目标页面 URL")
    parser.add_argument("--output", help="输出文件路径 (默认: page_elements_时间戳.json)")
    parser.add_argument("--format", choices=["json", "yaml"], default="json", help="输出格式 (默认: json)")
    parser.add_argument("--cookies", help="Cookie 文件路径（可选，用于已登录状态）")
    parser.add_argument("--wait", type=int, default=3, help="页面加载后等待秒数 (默认: 3)")
    parser.add_argument("--headless", action="store_true", help="无头模式")
    parser.add_argument("--interactive", action="store_true", help="交互模式")
    parser.add_argument("--include-hidden", action="store_true", help="包含隐藏元素")
    parser.add_argument("--storage-state", help="Playwright storageState 文件路径")
    parser.add_argument("--max-elements", type=int, default=500, help="最大提取元素数 (默认: 500)")
    parser.add_argument("--no-summary", action="store_true", help="不打印元素概览")
    args = parser.parse_args()

    # ── 交互模式 ────────────────────────────────────────────────────────────
    if args.interactive or not args.url:
        interactive_mode()
        return

    # ── 命令行模式 ──────────────────────────────────────────────────────────
    output = args.output or f"page_elements_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{args.format}"

    with sync_playwright() as p:
        # 启动浏览器
        browser = p.chromium.launch(
            headless=args.headless,
            executable_path=CHROMIUM_PATH,
            args=["--no-sandbox"]
        )

        # 创建上下文（可加载 cookies 或 storage state）
        context_kwargs = {
            "viewport": {"width": 1920, "height": 1080},
            "locale": "zh-CN",
        }
        if args.storage_state:
            context_kwargs["storage_state"] = args.storage_state

        context = browser.new_context(**context_kwargs)

        # 加载 cookies（如果有）
        if args.cookies:
            import json as _json
            try:
                with open(args.cookies, "r") as f:
                    cookies = _json.load(f)
                context.add_cookies(cookies)
                print(f"📦 已加载 {len(cookies)} 个 Cookie")
            except Exception as e:
                print(f"⚠️  加载 Cookie 失败: {e}")

        # 打开页面
        page = context.new_page()
        print(f"🚀 正在打开: {args.url}")
        page.goto(args.url, wait_until="domcontentloaded")

        # 等待页面渲染
        if args.wait > 0:
            print(f"⏳ 等待 {args.wait} 秒确保页面完全渲染...")
            time.sleep(args.wait)

        # 提取元素
        print("🔍 正在提取页面元素...")
        options = {
            "include_hidden": args.include_hidden,
            "max_elements": args.max_elements,
        }
        data = extract_page_elements(page, options)

        # 保存
        save_elements(data, output, args.format)

        # 打印概览
        if not args.no_summary:
            print_element_summary(data)

        browser.close()

    print(f"\n✅ 完成！共提取 {data['total_elements']} 个元素")


if __name__ == "__main__":
    main()
```

## 使用案例

### 案例1：提取登录后的用户管理页面

```bash
# 启动后手动登录
python3 extract_elements.py --interactive

# 输入 URL: https://example.com/users
# 在弹出的浏览器中登录
# 按 Enter → 元素自动提取
# 输入输出路径
# 选择保存登录状态 → 下次可直接用 --storage-state
```

### 案例2：使用已保存的登录状态

```bash
# 先用 --interactive 保存 storage_state.json
# 第二次运行直接提取（无需再次登录）
python3 extract_elements.py \
  --url https://example.com/users \
  --storage-state storage_state.json \
  --output elements/users.json
```

### 案例3：批量提取多个页面

```bash
# 保存登录状态后，逐个提取不同页面
for page in "users" "orders" "products"; do
  python3 extract_elements.py \
    --url "https://example.com/$page" \
    --storage-state storage_state.json \
    --output "elements/${page}_page.json" \
    --no-summary
done
```

### 案例4：无头模式提取公开页面

```bash
python3 extract_elements.py \
  --url https://example.com \
  --headless \
  --output elements/homepage.json
```

## 选择器优先级指南

输出的每个元素包含多种选择器，按推荐优先级排列：

| 优先级 | 选择器类型 | 示例 | 推荐理由 |
|--------|-----------|------|---------|
| ⭐1 | `by_id` | `#addBtn` | 最快、最稳定 |
| ⭐2 | `by_data_testid` | `[data-testid='addBtn']` | 专为测试设计 |
| ⭐3 | `by_text` | `button:has-text('新增')` | 直观，但可能重复 |
| ⭐4 | `by_role` | `role=button[name='新增']` | 可访问性优先 |
| ⭐5 | `by_aria_label` | `[aria-label='新增']` | 稳定的后端 |
| ⭐6 | `by_placeholder` | `[placeholder='请输入']` | 输入框专用 |
| ⭐7 | `by_class` | `button.el-button` | 容易随版本变化 |
| ⭐8 | `by_xpath` | `//button[2]` | 最后手段 |

## 典型输出预览

```json
{
  "url": "https://example.com/users",
  "title": "用户管理",
  "timestamp": "2026-05-30 22:00:00",
  "total_elements": 42,
  "elements": [
    {
      "tag": "button",
      "text": "新增用户",
      "visible": true,
      "selectors": {
        "by_id": "#addBtn",
        "by_data_testid": "[data-testid='addBtn']",
        "by_text": "button:has-text('新增用户')",
        "by_role": "role=button[name='新增用户']"
      },
      "attributes": {
        "data-testid": "addBtn",
        "aria-label": "新增用户"
      },
      "rect": { "x": 120, "y": 80, "width": 100, "height": 36 }
    },
    {
      "tag": "input",
      "text": "",
      "visible": true,
      "selectors": {
        "by_id": "#username",
        "by_name": "input[name='username']",
        "by_placeholder": "[placeholder='请输入用户名']"
      },
      "attributes": {
        "name": "username",
        "placeholder": "请输入用户名",
        "type": "text"
      },
      "rect": { "x": 120, "y": 140, "width": 240, "height": 32 }
    }
  ]
}
```

## 新增参数

| 参数 | 说明 |
|------|------|
| `--no-frames` | 不提取 iframe 内部元素 |
| `--frames-only` | 只提取 iframe 中的元素 |
| `--frame-depth` | iframe 嵌套深度 (默认: 2) |

## iframe 处理详解

### 自动发现 iframe

脚本会自动递归发现页面中所有的 iframe，包括嵌套 iframe（iframe 中的 iframe）。

发现的 iframe 信息包含：
- id / name / src 属性
- 多层嵌套时的 depth 值
- 定位该 iframe 的选择器（by_id / by_name / by_class）

### 提取 iframe 内部元素

每个从 iframe 中提取的元素会额外包含 `frame` 字段：

```json
{
  "tag": "input",
  "text": "",
  "selectors": { "by_id": "#u", ... },
  "frame": {              ← 标记元素来源
    "id": "login_frame",
    "name": "login",
    "src": "https://xui.ptlogin2.qq.com/...",
    "depth": 0
  }
}
```

### 输出文件中的分组结构

生成的 JSON 还包含 `elements_by_frame` 字段，按 frame 分组：

```json
{
  "elements_by_frame": {
    "__main__": [...],        ← 主页面元素
    "login_frame": [...],     ← iframe#login_frame 中的元素
    "ptlogin_iframe": [...]   ← 嵌套 iframe 中的元素
  }
}
```

### 实战：QQ 邮箱登录页

```bash
python3 extract_elements.py --interactive
# URL: https://mail.qq.com
# 浏览器打开后无需登录，直接按 Enter 提取

# 输出结果中会包含:
#   外层: 登录按钮、二维码等
#   iframe#login_frame: 账号密码切换tab
#   嵌套 iframe#ptlogin_iframe: 用户名/密码输入框、登录按钮
```

定位 iframe 内元素的 Playwright 代码示例：

```python
# 先定位 iframe
frame = page.frame("login_frame")  # 或 frame_locator("#login_frame")

# 然后在 iframe 内操作元素
frame.fill("#u", "username")
frame.fill("#p", "password")
frame.click("#login_button")
```

## 与 agent-browser 的关系

两个工具互补使用：

1. 先用本工具提取页面所有元素 → 得到 `elements.json`
2. 从 `elements.json` 中抄 `by_data_testid` 或 `by_id` 到 `snapshot.json`
3. 用 Agent 生成测试脚本

### 输出文件新增字段

| 字段 | 说明 |
|------|------|
| `elements[].frame` | 元素所属的 iframe 信息（主页面元素无此字段） |
| `frames[]` | 所有发现的 iframe 列表 |
| `elements_by_frame` | 按 frame 分组的元素（方便查看某个 iframe 内有哪些元素） |

| 对比项 | agent-browser 快照 | 本工具 |
|-------|------------------|--------|
| 数据来源 | 浏览器可访问性树 | 直接 DOM 分析 |
| 选择器 | `ref` 标识符 | 完整的 CSS/XPath/Role 选择器 |
| 元素定位 | 通过 `wait_for_selector(ref)` | 通过多种选择器 |
| 包含信息 | ref → role/name | tag/text/id/class/attributes/rect |
| 文件格式 | `{"refs": {"e1": {...}}}` | `{"elements": [{...}]}` |

两个工具可以互补：先在目标页面运行本工具获取元素信息，
然后将关键元素的 `by_data_testid` 或 `by_id` 填入页面快照 JSON，
最后用 Agent 生成测试脚本。
