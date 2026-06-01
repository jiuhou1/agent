#!/usr/bin/env python3
"""
页面元素提取器 — Page Element Extractor
v2.0 - 新增完整 iframe 支持

登录目标页面后，自动提取所有可交互元素（含 iframe 内部元素）
并导出为结构化文件。基于 Playwright + Chromium。

用法:
  python3 extract_elements.py --url https://example.com --output elements.json
  python3 extract_elements.py --url https://example.com --interactive
  python3 extract_elements.py --url https://example.com --format yaml
  python3 extract_elements.py --url https://example.com --frames-only  # 只提取 iframe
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
try:
    from playwright.sync_api import sync_playwright, Page, Frame, ElementHandle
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
# 元素提取核心
# ════════════════════════════════════════════════════════════════════════════════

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
    return " ".join(text.split())[:120]


def build_selectors(el: ElementHandle) -> Dict[str, str]:
    """
    为元素构建多种选择器。

    返回示例:
    {
        "by_id": "#username",
        "by_text": "button:has-text('登录')",
        "by_data_testid": "[data-testid='loginBtn']",
        "by_role": "role=button[name='登录']",
        "by_placeholder": "[placeholder='请输入']",
    }
    """
    selectors = {}

    # 1. id
    el_id = el.get_attribute("id")
    if el_id:
        selectors["by_id"] = f"#{el_id}"

    # 2. data-testid / data-test / data-cy / data-qa
    for attr in ["data-testid", "data-test", "data-cy", "data-qa"]:
        val = el.get_attribute(attr)
        if val:
            selectors[f"by_{attr.replace('-', '_')}"] = f"[{attr}='{val}']"

    # 3. aria-label
    aria = el.get_attribute("aria-label")
    if aria:
        selectors["by_aria_label"] = f"[aria-label='{aria}']"

    # 4. name 属性
    name = el.get_attribute("name")
    if name:
        tag = el.evaluate("e => e.tagName.toLowerCase()")
        selectors["by_name"] = f"{tag}[name='{name}']"

    # 5. placeholder
    placeholder = el.get_attribute("placeholder")
    if placeholder:
        selectors["by_placeholder"] = f"[placeholder='{placeholder}']"

    # 6. 文本内容（按钮、链接、标题）
    tag = el.evaluate("e => e.tagName.toLowerCase()")
    text = sanitize_text(el.inner_text())
    if text and tag in ("button", "a", "span", "label", "h1", "h2", "h3", "h4", "h5", "h6"):
        if tag == "button" or el.get_attribute("role") == "button":
            selectors["by_text"] = f"button:has-text('{text}')"
        elif tag == "a" or el.get_attribute("role") == "link":
            selectors["by_text"] = f"a:has-text('{text}')"
        else:
            selectors["by_text"] = f"text={text}"

    # 7. ARIA role
    role = el.get_attribute("role")
    if role:
        accessible_name = el.evaluate("""el => {
            try { return el.accessibleName || el.getAttribute('aria-label') || ''; }
            catch(e) { return ''; }
        }""")
        if accessible_name:
            selectors["by_role"] = f"role={role}[name='{accessible_name}']"

    # 8. class
    class_attr = el.get_attribute("class")
    if class_attr:
        classes = class_attr.strip().split()
        if classes:
            selectors["by_class"] = f"{tag}.{'.'.join(classes[:3])}"

    return selectors


def extract_single_element(el: ElementHandle, frame_info: Optional[Dict] = None) -> Optional[Dict]:
    """
    提取单个元素的信息。

    参数:
        el:         Playwright 元素句柄
        frame_info: 元素所在的 iframe 信息（None 表示主页面）

    返回:
        元素信息字典，包含 tag, text, selectors, attributes, rect, frame 等
    """
    try:
        tag = el.evaluate("e => e.tagName ? e.tagName.toLowerCase() : 'unknown'")
    except:
        return None

    # 跳过无意义的标签
    if tag in ("script", "style", "noscript", "template", "meta", "link", "br", "hr", "iframe"):
        return None

    # 跳过不可见元素
    try:
        if not el.is_visible():
            return None
    except:
        return None

    text = sanitize_text(el.inner_text())

    # 跳过纯装饰性容器
    if tag in ("div", "span", "section", "article", "nav", "header", "footer", "main", "aside"):
        has_interaction = any([
            el.get_attribute("role"), el.get_attribute("data-testid"),
            el.get_attribute("aria-label"), el.get_attribute("onclick"), text,
        ])
        if not has_interaction:
            return None

    info = {
        "tag": tag,
        "text": text,
        "selectors": build_selectors(el),
    }

    # 标记 iframe 归属
    if frame_info:
        info["frame"] = frame_info

    # 收集关键属性
    attrs = {}
    for attr_name in KEY_ATTRIBUTES:
        val = el.get_attribute(attr_name)
        if val:
            attrs[attr_name] = val
    for extra in ["disabled", "readonly", "required", "checked", "selected", "onclick"]:
        val = el.get_attribute(extra)
        if val is not None:
            attrs[extra] = val
    try:
        data_attrs = el.evaluate("""el => {
            const r = {}; for (const a of el.attributes)
                if (a.name.startsWith('data-')) r[a.name] = a.value;
            return r;
        }""")
        if data_attrs:
            attrs.update(data_attrs)
    except:
        pass
    if attrs:
        info["attributes"] = attrs

    # 获取位置和尺寸
    try:
        box = el.bounding_box()
        if box:
            info["rect"] = {k: round(v, 1) for k, v in box.items()}
    except:
        pass

    return info


def extract_elements_from_frame(
    frame: Frame,
    frame_info: Optional[Dict] = None,
    seen: Optional[set] = None,
) -> List[Dict]:
    """
    从指定的 frame 中提取所有可交互元素。

    使用 4 种策略全面扫描:
      1. 按标签名（button, a, input 等）
      2. 按 aria role
      3. 按 data-testid 属性
      4. 按 id 属性

    参数:
        frame:      Playwright Frame 对象（可以是主页面或 iframe）
        frame_info: frame 的描述信息（None 表示主页面）
        seen:       全局去重集合

    返回:
        元素信息列表
    """
    if seen is None:
        seen = set()

    elements = []

    def try_add(el_handle):
        info = extract_single_element(el_handle, frame_info)
        if info and info.get("selectors"):
            # 用选择器作为去重键
            key = json.dumps(info["selectors"], sort_keys=True)
            # 加上 frame 信息去重（不同 iframe 中同 id 的元素不算重复）
            if frame_info:
                key = f"{frame_info.get('id','')}:{key}"
            if key not in seen:
                seen.add(key)
                elements.append(info)

    # ── 策略1: 按标签名遍历 ────────────────────────────────────────────────
    for tag in ["button", "a", "input", "select", "textarea", "img", "label"]:
        for h in frame.locator(tag).all():
            try:
                try_add(h)
            except:
                continue

    # ── 策略2: 按 ARIA role ────────────────────────────────────────────────
    for role in [
        "button", "link", "checkbox", "radio", "tab", "menuitem",
        "combobox", "textbox", "searchbox", "switch", "slider",
        "heading", "listbox", "option", "dialog", "tooltip",
    ]:
        for h in frame.get_by_role(role).all():
            try:
                try_add(h.element_handle())
            except:
                continue

    # ── 策略3: data-testid ─────────────────────────────────────────────────
    for h in frame.locator("[data-testid]").all():
        try:
            try_add(h)
        except:
            continue

    # ── 策略4: 带 id 且有文本的容器元素 ────────────────────────────────────
    for h in frame.locator("div[id], span[id], li[id], td[id], th[id]").all():
        try:
            info = extract_single_element(h, frame_info)
            if info and info.get("text") and info.get("selectors"):
                key = json.dumps(info["selectors"], sort_keys=True)
                if frame_info:
                    key = f"{frame_info.get('id','')}:{key}"
                if key not in seen:
                    seen.add(key)
                    elements.append(info)
        except:
            continue

    return elements


# ════════════════════════════════════════════════════════════════════════════════
# iframe 检测与遍历
# ════════════════════════════════════════════════════════════════════════════════

def discover_iframes(page: Page, max_depth: int = 3) -> List[Dict]:
    """
    递归发现页面中所有的 iframe，返回 iframe 信息列表。

    参数:
        page:      Playwright 页面对象
        max_depth: 最大嵌套深度（防止无限递归）

    返回:
        [{
            "id": "login_frame",           # iframe 的 id 属性
            "name": "login",               # iframe 的 name 属性
            "src": "https://...",          # iframe 的 src 属性
            "selectors": {...},            # 定位该 iframe 的选择器
            "depth": 0,                    # 嵌套深度
            "parent": null,                # 父 frame 的描述
            "child_count": 12,             # 该 iframe 内部的元素数量
        }]
    """
    frames_info = []

    def _discover(frame_obj, depth=0, parent_info=None):
        if depth > max_depth:
            return

        # 获取该 frame 中所有的 <iframe> 标签
        try:
            child_iframes = frame_obj.locator("iframe").all()
        except:
            child_iframes = []

        for iframe_el in child_iframes:
            try:
                iframe_id = iframe_el.get_attribute("id") or ""
                iframe_name = iframe_el.get_attribute("name") or ""
                iframe_src = iframe_el.get_attribute("src") or ""
                iframe_class = iframe_el.get_attribute("class") or ""

                # 构建 iframe 自身的选择器
                frame_selectors = {}
                if iframe_id:
                    frame_selectors["by_id"] = f"#{iframe_id}"
                if iframe_name:
                    frame_selectors["by_name"] = f'iframe[name="{iframe_name}"]'
                if iframe_class:
                    classes = iframe_class.strip().split()
                    if classes:
                        frame_selectors["by_class"] = f"iframe.{'.'.join(classes[:2])}"

                frame_info = {
                    "id": iframe_id,
                    "name": iframe_name,
                    "src": iframe_src[:200],  # 截断过长的 src
                    "selectors": frame_selectors,
                    "depth": depth,
                    "parent": parent_info,
                }

                # 通过 Playwright 的 frame 对象定位
                # 方式1: 通过 name 属性
                child_frame = None
                for f in page.frames:
                    if f.name == iframe_name:
                        child_frame = f
                        break
                # 方式2: 通过 url 匹配
                if not child_frame:
                    for f in page.frames:
                        if iframe_src and iframe_src in f.url:
                            child_frame = f
                            break
                # 方式3: 通过 id 属性构建选择器
                if not child_frame and iframe_id:
                    try:
                        child_frame = frame_obj.locator(f"#{iframe_id}").content_frame
                    except:
                        pass

                if child_frame:
                    frames_info.append(frame_info)

                    # 递归发现子 iframe 中的 iframe
                    _discover(child_frame, depth + 1, {
                        "id": iframe_id,
                        "name": iframe_name,
                        "src": iframe_src[:100],
                    })
            except:
                continue

    _discover(page)
    return frames_info


def resolve_frame(page: Page, frame_info: Dict) -> Optional[Frame]:
    """
    根据 frame_info 获取 Playwright Frame 对象。

    支持多种定位方式:
      1. 通过 name 属性
      2. 通过 URL 匹配
      3. 通过 id 选择器

    参数:
        page:       Playwright 页面对象
        frame_info: iframe 信息字典

    返回:
        Playwright Frame 对象，或 None（未找到）
    """
    # 方式1: 按 name
    if frame_info.get("name"):
        for f in page.frames:
            if f.name == frame_info["name"]:
                return f

    # 方式2: 按 src URL
    if frame_info.get("src"):
        for f in page.frames:
            if frame_info["src"] in f.url:
                return f

    # 方式3: 按 id 选择器
    if frame_info.get("id"):
        try:
            frame_el = page.locator(f"#{frame_info['id']}")
            return frame_el.content_frame
        except:
            pass

    # 方式4: 遍历全部 frame 尝试
    for f in page.frames:
        if f.name == frame_info.get("name", ""):
            return f

    return None


# ════════════════════════════════════════════════════════════════════════════════
# 主提取函数
# ════════════════════════════════════════════════════════════════════════════════

def extract_page_elements(page: Page, include_frames: bool = True, max_depth: int = 2) -> Dict:
    """
    从页面中提取所有元素（可选包含 iframe 内部元素）。

    参数:
        page:           Playwright 页面对象
        include_frames: 是否提取 iframe 内部元素（默认 True）
        max_depth:      iframe 最大嵌套深度

    返回:
        {
            "url": "...",
            "title": "...",
            "timestamp": "...",
            "total_elements": 85,
            "total_frames": 3,
            "frames": [...iframe信息...],
            "elements": [...所有元素...],
            "elements_by_frame": {...按frame分组的元素...}
        }
    """
    result = {
        "url": page.url,
        "title": page.title(),
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    all_elements = []
    seen = set()
    frames_info = []

    # ── 1. 提取主页面的元素（frame_info = None 代表主页面） ────────────────
    main_elements = extract_elements_from_frame(page, frame_info=None, seen=seen)
    all_elements.extend(main_elements)

    # ── 2. 发现并提取 iframe 内部元素 ──────────────────────────────────────
    if include_frames:
        frames_info = discover_iframes(page, max_depth=max_depth)
        result["total_frames"] = len(frames_info)

        for fi in frames_info:
            child_frame = resolve_frame(page, fi)
            if child_frame:
                try:
                    frame_elements = extract_elements_from_frame(
                        child_frame,
                        frame_info={
                            "id": fi.get("id", ""),
                            "name": fi.get("name", ""),
                            "src": fi.get("src", "")[:100],
                            "depth": fi.get("depth", 0),
                        },
                        seen=seen,
                    )
                    # 标记每个元素来源
                    for el in frame_elements:
                        el["_from_frame"] = {
                            "id": fi.get("id", ""),
                            "name": fi.get("name", ""),
                        }
                    all_elements.extend(frame_elements)
                    fi["child_count"] = len(frame_elements)
                except Exception as e:
                    fi["error"] = str(e)[:100]
                    fi["child_count"] = 0
            else:
                fi["error"] = "无法解析 frame"
                fi["child_count"] = 0

    # ── 3. 排序：主页面元素按位置排，iframe 元素按 frame 分组排在后面 ────
    main_sorted = [e for e in all_elements if "_from_frame" not in e]
    frame_sorted = [e for e in all_elements if "_from_frame" in e]

    main_sorted.sort(key=lambda e: (
        e.get("rect", {}).get("y", 0),
        e.get("rect", {}).get("x", 0),
    ))

    # 按 frame id 分组排序
    frame_sorted.sort(key=lambda e: (
        e["_from_frame"].get("id", ""),
        e.get("rect", {}).get("y", 0),
        e.get("rect", {}).get("x", 0),
    ))

    result["total_elements"] = len(all_elements)
    result["elements"] = main_sorted + frame_sorted
    result["elements_by_frame"] = {
        "__main__": main_sorted,
    }
    for fi in frames_info:
        fid = fi.get("id", fi.get("name", f"frame_{fi.get('depth', 0)}"))
        result["elements_by_frame"][fid] = [
            e for e in frame_sorted
            if e.get("_from_frame", {}).get("id") == fi.get("id", "")
        ]

    if frames_info:
        result["frames"] = frames_info

    return result


# ════════════════════════════════════════════════════════════════════════════════
# iframe 信息输出
# ════════════════════════════════════════════════════════════════════════════════

def print_frames_summary(data: Dict):
    """打印 iframe 摘要信息。"""
    frames = data.get("frames", [])
    if not frames:
        return

    print(f"\n📦 iframe 框架 ({len(frames)} 个):")
    for fi in frames:
        fid = fi.get("id", "") or fi.get("name", "") or "(无标识)"
        src = fi.get("src", "")[:50]
        count = fi.get("child_count", 0)
        err = fi.get("error", "")
        err_info = f" ⚠️ {err}" if err else ""
        print(f"   📄 [{fid}] {count} 个元素, src: {src}{err_info}")
        # 打印 frame 选择器
        sels = fi.get("selectors", {})
        if sels.get("by_id"):
            print(f"       定位: {sels['by_id']}")
        elif sels.get("by_name"):
            print(f"       定位: {sels['by_name']}")


def print_summary(data: Dict):
    """打印完整的元素概览。"""
    print(f"\n{'='*60}")
    print(f"📊 页面元素概览")
    print(f"{'='*60}")
    print(f"   URL: {data['url']}")
    print(f"   标题: {data['title']}")
    print(f"   元素总数: {data['total_elements']}")
    frames = data.get("frames", [])
    if frames:
        print(f"   iframe 数: {len(frames)}")
    print(f"{'-'*60}")

    # 按标签分组
    from collections import Counter
    tag_counts = Counter(el["tag"] for el in data["elements"])
    print(f"\n📋 类型统计:")
    for tag, count in tag_counts.most_common():
        print(f"   <{tag}>: {count} 个")

    # iframe 摘要
    print_frames_summary(data)

    # 前15个元素
    print(f"\n🔝 前15个元素:")
    for i, el in enumerate(data["elements"][:15], 1):
        sel = el.get("selectors", {})
        best = sel.get("by_id") or sel.get("by_data_testid") or sel.get("by_text") or ""
        frame_info = el.get("_from_frame", {})
        frame_tag = f" [📦{frame_info.get('id','')}]" if frame_info else ""
        print(f"   {i:2d}. [{el['tag']:8}]{frame_tag} {el.get('text','')[:35]:35s} → {best}")


# ════════════════════════════════════════════════════════════════════════════════
# 导出
# ════════════════════════════════════════════════════════════════════════════════

def save_elements(data: Dict, output_path: str, fmt: str = "json"):
    """将提取结果保存到文件。"""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "yaml" and HAS_YAML:
        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
    else:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"\n✅ 已保存 {data['total_elements']} 个元素到 {path}")
    print(f"   URL: {data['url']}")
    frames = data.get("frames", [])
    if frames:
        print(f"   含 {len(frames)} 个 iframe")


# ════════════════════════════════════════════════════════════════════════════════
# 交互模式
# ════════════════════════════════════════════════════════════════════════════════

def interactive_mode(args):
    """交互式引导用户操作。"""
    print("\n🧑‍💻 页面元素提取器 — 交互模式 (含 iframe 支持)")
    print("=" * 60)
    print("流程: 输入URL → 浏览器中手动登录 → 自动提取(含iframe) → 保存")
    print("=" * 60)

    url = input("\n🔗 目标页面 URL: ").strip()
    if not url:
        print("❌ URL 不能为空")
        return

    default_out = f"elements_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    output = input(f"📁 输出文件 (默认: {default_out}): ").strip() or default_out
    fmt = input("📄 格式 (json/yaml, 默认: json): ").strip() or "json"
    wait = input("⏳ 等待秒数 (默认: 3, 动态页面可设5-10): ").strip()
    wait = int(wait) if wait.isdigit() else 3
    inc_frames = input("📦 提取 iframe 内部元素？(Y/n): ").strip().lower()
    inc_frames = inc_frames != "n"

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            executable_path=CHROMIUM_PATH,
            args=["--no-sandbox"],
        )
        ctx = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            locale="zh-CN",
        )
        page = ctx.new_page()
        page.goto(url, wait_until="domcontentloaded")

        print("\n👆 浏览器已打开，请手动登录。登录后回到此终端按 Enter 继续...")
        input()

        if wait > 0:
            print(f"⏳ 等待 {wait}s 确保动态内容完成渲染...")
            time.sleep(wait)

        print("\n🔍 正在提取元素..." + (" (含 iframe)" if inc_frames else ""))
        data = extract_page_elements(page, include_frames=inc_frames)
        save_elements(data, output, fmt)
        print_summary(data)

        # 询问保存登录状态
        save_state = input("\n💾 保存登录状态以便下次直接使用？(y/N): ").strip().lower()
        if save_state == "y":
            sp = input("   路径 (默认: storage_state.json): ").strip() or "storage_state.json"
            ctx.storage_state(path=sp)
            print(f"   ✅ 登录状态已保存到 {sp}")

        browser.close()


# ════════════════════════════════════════════════════════════════════════════════
# CLI
# ════════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="页面元素提取器 v2.0 — 提取页面所有元素(含iframe)，生成结构化选择器文件",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--url", help="目标页面 URL")
    parser.add_argument("--output", help="输出文件路径 (默认自动生成)")
    parser.add_argument("--format", choices=["json", "yaml"], default="json", help="输出格式")
    parser.add_argument("--cookies", help="Cookie 文件路径")
    parser.add_argument("--wait", type=int, default=3, help="页面加载后等待秒数")
    parser.add_argument("--headless", action="store_true", help="无头模式")
    parser.add_argument("--interactive", action="store_true", help="交互模式")
    parser.add_argument("--storage-state", help="Playwright storageState 文件路径")
    parser.add_argument("--no-frames", action="store_true", help="不提取 iframe 内部元素")
    parser.add_argument("--frames-only", action="store_true", help="只提取 iframe 元素，不提取主页面")
    parser.add_argument("--frame-depth", type=int, default=2, help="iframe 嵌套深度 (默认: 2)")
    parser.add_argument("--no-summary", action="store_true", help="不打印元素概览")
    args = parser.parse_args()

    if args.interactive or not args.url:
        interactive_mode(args)
        return

    # ── 命令行模式 ──────────────────────────────────────────────────────────
    output = args.output or f"elements_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{args.format}"

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=args.headless,
            executable_path=CHROMIUM_PATH,
            args=["--no-sandbox"],
        )
        ctx_kw = {"viewport": {"width": 1920, "height": 1080}, "locale": "zh-CN"}
        if args.storage_state:
            ctx_kw["storage_state"] = args.storage_state
        ctx = browser.new_context(**ctx_kw)

        if args.cookies:
            with open(args.cookies) as f:
                ctx.add_cookies(json.load(f))

        page = ctx.new_page()
        print(f"🚀 打开: {args.url}")
        page.goto(args.url, wait_until="domcontentloaded")
        if args.wait > 0:
            print(f"⏳ 等待 {args.wait}s ...")
            time.sleep(args.wait)

        include_frames = not args.no_frames
        print(f"🔍 提取元素..." + (" (含 iframe)" if include_frames else ""))

        data = extract_page_elements(
            page,
            include_frames=include_frames,
            max_depth=args.frame_depth,
        )

        # 如果只提取 iframe
        if args.frames_only:
            data["elements"] = [e for e in data["elements"] if "_from_frame" in e]
            data["total_elements"] = len(data["elements"])

        save_elements(data, output, args.format)
        if not args.no_summary:
            print_summary(data)

        browser.close()

    print(f"\n✅ 完成！共 {data['total_elements']} 个元素"
          + (f"，{data.get('total_frames', 0)} 个 iframe" if include_frames else ""))


if __name__ == "__main__":
    main()
