"""
╔══════════════════════════════════════════════════════════════════╗
║  Git Utilities — Git 工具模块                                   ║
║  克隆前端仓库 + 静态元素提取 + 快照合并                          ║
╚══════════════════════════════════════════════════════════════════╝

功能:
  1. ensure_git_repo()     — 克隆或拉取前端代码仓库
  2. analyze_static_repo() — 扫描前端源码文件（.vue/.jsx/.tsx/.html），
                             提取页面元素（按钮、输入框、链接等）
  3. merge_snapshots()     — 将动态快照（agent-browser采集）与静态分析结果合并，
                             提高元素覆盖率

使用场景:
  当你有前端仓库的访问权限时，Agent 可以自动拉取源码，
  从中提取 data-testid、id、按钮文本等元素信息，
  与运行时采集的动态快照互补。
"""

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


# ════════════════════════════════════════════════════════════════════════════════
# 1. Git 操作
# ════════════════════════════════════════════════════════════════════════════════

def ensure_git_repo(
    repo_url: str,
    branch: str = "main",
    local_path: str = "./frontend_repo",
    shallow: bool = True,
) -> Path:
    """
    克隆或拉取 Git 仓库。

    策略:
      - 如果本地目录已存在，执行 git fetch + reset 更新到最新
      - 如果本地目录不存在，执行 git clone --depth 1（浅克隆，加速）
      - 如果 git 命令执行失败，抛出 RuntimeError

    参数:
        repo_url:   Git 远程地址（支持 HTTPS 和 SSH）
        branch:     目标分支（默认: main）
        local_path: 本地存储路径（默认: ./frontend_repo）
        shallow:    是否使用 --depth 1 浅克隆（默认: True，节省带宽）

    返回:
        本地仓库的根目录路径

    异常:
        RuntimeError: Git 命令执行失败或 git 命令未安装
    """
    local = Path(local_path).resolve()

    if local.exists():
        # ── 已存在 → 拉取更新 ──────────────────────────────────────────────
        print(f"📂 本地代码仓已存在: {local}，正在拉取最新代码...")
        try:
            # 先 fetch 远程分支
            subprocess.run(
                ["git", "-C", str(local), "fetch", "origin", branch],
                check=True, capture_output=True, text=True, timeout=60,
            )
            # hard reset 到远程分支（处理 force push 的情况）
            subprocess.run(
                ["git", "-C", str(local), "reset", "--hard", f"origin/{branch}"],
                check=True, capture_output=True, text=True, timeout=30,
            )
            print(f"   ✅ 已更新到 origin/{branch}")
        except subprocess.CalledProcessError as e:
            print(f"   ⚠️  git pull 失败: {e.stderr[:200]}，使用现有代码")
        except FileNotFoundError:
            print("   ⚠️  未找到 git 命令，请安装 Git")
    else:
        # ── 不存在 → 全新克隆 ──────────────────────────────────────────────
        print(f"📥 正在克隆代码仓: {repo_url} -> {local}")
        local.parent.mkdir(parents=True, exist_ok=True)

        # 构建 git clone 命令
        cmd = ["git", "clone", "-b", branch, repo_url, str(local)]
        if shallow:
            # --depth 1 只克隆最新版本，减少下载量
            cmd.insert(2, "--depth")
            cmd.insert(3, "1")

        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120)
            print(f"   ✅ 克隆完成")
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"Git 克隆失败: {e.stderr}")
        except FileNotFoundError:
            raise RuntimeError("未找到 git 命令，请先安装 Git")

    return local


# ════════════════════════════════════════════════════════════════════════════════
# 2. 静态元素提取
# ════════════════════════════════════════════════════════════════════════════════

# 扫描的文件扩展名（支持常见前端框架）
FRONTEND_EXTENSIONS = [".vue", ".jsx", ".tsx", ".html", ".svelte", ".astro"]

# 正则表达式模式集合：每种模式对应一种元素提取方式
PATTERNS = {
    # data-testid 属性（推荐的做法，最稳定的选择器）
    "data_testid": re.compile(
        r'data-testid\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE
    ),
    # data-test 属性（另一种常见约定）
    "data_test": re.compile(
        r'data-test\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE
    ),
    # id 属性（常用但不稳定的选择器，可能随版本变化）
    "id": re.compile(
        r'id\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE
    ),
    # <button> 按钮文本
    "button": re.compile(
        r'<button[^>]*>([^<]+)</button>', re.IGNORECASE | re.DOTALL
    ),
    # <a> 链接文本
    "link": re.compile(
        r'<a\s+(?:[^>]*?\s+)?href=["\'][^"\']*["\'][^>]*>([^<]+)</a>',
        re.IGNORECASE | re.DOTALL,
    ),
    # <input placeholder="xxx"> 输入框的占位文本
    "input_placeholder": re.compile(
        r'<input[^>]*placeholder\s*=\s*["\']([^"\']+)["\'][^>]*>',
        re.IGNORECASE,
    ),
    # aria-label 无障碍标签
    "aria_label": re.compile(
        r'aria-label\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE
    ),
    # Element UI <el-button> 按钮
    "el_button": re.compile(
        r'<el-button[^>]*>([^<]+)</el-button>', re.IGNORECASE | re.DOTALL
    ),
    # Ant Design <Button> 按钮
    "ant_btn": re.compile(
        r'<Button[^>]*>([^<]+)</Button>', re.IGNORECASE | re.DOTALL
    ),
}


def _extract_elements_from_content(
    content: str,
    source_file: str = "",
) -> List[Dict[str, str]]:
    """
    从单个文件的源代码中提取 UI 元素。

    使用正则表达式匹配各种常见的元素模式，
    返回元素信息的字典列表。

    参数:
        content:     文件源码内容
        source_file: 源文件路径（用于日志和调试）

    返回:
        元素信息列表，每个元素包含 role, name, selector, source_file 字段
    """
    elements = []
    seen_selectors: Set[str] = set()

    # 遍历所有正则模式
    for pattern_name, pattern in PATTERNS.items():
        for match in pattern.finditer(content):
            text = match.group(1).strip()
            if not text or text.isspace():
                continue

            # 根据模式类型确定元素角色和选择器
            if pattern_name in ("button", "el_button", "ant_btn"):
                # 按钮: 使用 text 选择器
                role = "button"
                selector = f"button:has-text('{text}')"
            elif pattern_name == "link":
                # 链接: 使用 text 选择器
                role = "link"
                selector = f"a:has-text('{text}')"
            elif pattern_name in ("input_placeholder",):
                # 带 placeholder 的输入框
                role = "textbox"
                name = f"输入框_{text}"
                selector = f'[placeholder="{text}"]'
                elements.append({
                    "role": role,
                    "name": name,
                    "selector": selector,
                    "placeholder": text,
                    "source_file": source_file,
                })
                continue
            elif pattern_name == "aria_label":
                # aria-label 属性
                role = "generic"
                selector = f'[aria-label="{text}"]'
            elif pattern_name in ("data_testid", "data_test"):
                # data-testid / data-test 属性
                role = "generic"
                name = text
                sel_attr = "data-testid" if pattern_name == "data_testid" else "data-test"
                selector = f'[{sel_attr}="{text}"]'
                elements.append({
                    "role": role,
                    "name": name,
                    "selector": selector,
                    "source_file": source_file,
                })
                continue
            elif pattern_name == "id":
                # id 属性
                role = "generic"
                selector = f"#{text}"
            else:
                continue

            # 按选择器去重（同一元素可能出现多次）
            if selector in seen_selectors:
                continue
            seen_selectors.add(selector)

            elements.append({
                "role": role,
                "name": text,
                "selector": selector,
                "source_file": source_file,
            })

    return elements


def analyze_static_repo(
    repo_path: Path,
    extensions: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    遍历前端仓库，从所有源码文件中提取 UI 元素。

    扫描策略:
      - 跳过 node_modules, .git, dist 等无关目录
      - 覆盖 .vue / .jsx / .tsx / .html / .svelte / .astro 文件
      - 跨文件去重，优先保留 data-testid 等稳定选择器

    参数:
        repo_path:  前端项目的根目录
        extensions: 要扫描的文件扩展名列表

    返回:
        与动态快照格式一致的快照字典:
        {
            "refs": {
                "static_1": {"role": "button", "name": "新增", "selector": "...", "source": "static"},
                ...
            },
            "url": None,
            "title": "静态代码分析 (frontend-app)"
        }
    """
    if extensions is None:
        extensions = FRONTEND_EXTENSIONS

    print(f"🔍 正在扫描前端代码: {repo_path}")

    all_elements = []
    # 跳过这些目录（非源代码目录）
    skipped_dirs = {
        "node_modules", ".git", "dist", "build", ".next",
        "__pycache__", "coverage", ".vscode", "public",
    }
    file_count = 0

    # 遍历所有匹配扩展名的文件
    for ext in extensions:
        for file_path in repo_path.rglob(f"*{ext}"):
            # 跳过非源码目录
            if any(part in skipped_dirs for part in file_path.parts):
                continue
            try:
                content = file_path.read_text(encoding="utf-8", errors="ignore")
                relative = str(file_path.relative_to(repo_path))
                elements = _extract_elements_from_content(content, relative)
                all_elements.extend(elements)
                if elements:
                    file_count += 1
            except Exception:
                continue

    # ── 跨文件去重 ──────────────────────────────────────────────────────────
    # 优先级: data-testid > aria-label > id > 按钮文本 > 链接文本
    unique: Dict[str, Dict[str, str]] = {}
    priority = {
        "data_testid": 3, "data_test": 3, "aria_label": 2,
        "id": 1, "button": 1, "link": 0,
    }

    for elem in all_elements:
        # 以角色+名称作为去重键
        dedup_key = f"{elem['role']}|{elem.get('name', '')}"
        selector = elem["selector"]

        existing = unique.get(dedup_key)
        if not existing:
            unique[dedup_key] = elem
        else:
            # 保留优先级更高的选择器
            existing_priority = 0
            new_priority = 0
            for prefix, pri in priority.items():
                if existing["selector"].startswith(f"[data-{prefix}"):
                    existing_priority = pri
                if selector.startswith(f"[data-{prefix}"):
                    new_priority = pri
            if new_priority > existing_priority:
                unique[dedup_key] = elem

    # ── 构建 refs 字典 ──────────────────────────────────────────────────────
    refs = {}
    for idx, (_, elem) in enumerate(
        sorted(unique.items(), key=lambda x: x[1].get("source_file", "")), 1
    ):
        ref_id = f"static_{idx}"
        refs[ref_id] = {
            "role": elem["role"],
            "name": elem.get("name", ""),
            "selector": elem["selector"],
            "source": "static",
            "source_file": elem.get("source_file", ""),
        }

    print(
        f"   ✅ 扫描完成: {len(list(repo_path.rglob('*')))} 个文件, "
        f"{file_count} 个源文件, 提取 {len(refs)} 个元素"
    )

    return {
        "refs": refs,
        "url": None,
        "title": f"静态代码分析 ({repo_path.name})",
    }


# ════════════════════════════════════════════════════════════════════════════════
# 3. 快照合并
# ════════════════════════════════════════════════════════════════════════════════

def merge_snapshots(
    dynamic: Optional[Dict[str, Any]],
    static: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    合并动态快照和静态分析结果。

    合并策略:
      - 动态快照的元素优先保留（运行时信息更准确）
      - 静态分析的元素作为补充，补充动态快照中缺失的元素
      - 按角色+名称进行去重
      - 按选择器进行二次去重

    参数:
        dynamic: 动态快照（由 agent-browser 采集，可含运行时信息）
        static:  静态快照（由源码分析提取，可含动态快照遗漏的元素）

    返回:
        合并后的快照字典

    示例:
        dynamic 有 5 个元素, static 有 20 个元素
        → 合并后可能得到 18 个元素（5 个动态 + 13 个静态补充）
    """
    if not dynamic and not static:
        # 两个都为空
        return {"refs": {}, "url": "", "title": "空快照"}
    if not dynamic:
        return static
    if not static:
        return dynamic

    # 以动态快照的 refs 为基础
    merged_refs = dict(dynamic.get("refs", {}))

    # 收集动态快照中已有的（角色, 名称）对，用于去重
    dynamic_names = {
        (e.get("role", ""), e.get("name", ""))
        for e in dynamic.get("refs", {}).values()
        if e.get("name")
    }

    added_count = 0
    for ref_id, elem in static.get("refs", {}).items():
        key = (elem.get("role", ""), elem.get("name", ""))
        # 也按选择器去重
        dynamic_selectors = {
            e.get("selector", "") for e in dynamic.get("refs", {}).values()
        }
        if key not in dynamic_names and elem.get("selector", "") not in dynamic_selectors:
            merged_refs[ref_id] = elem
            added_count += 1

    # 构建合并后的快照
    merged = dict(dynamic)
    merged["refs"] = merged_refs
    merged["title"] = f"{dynamic.get('title', '动态快照')} + 静态补充({added_count}个)"

    print(
        f"🔗 快照合并完成: 动态 {len(dynamic.get('refs', {}))} 个 + "
        f"静态补充 {added_count} 个 = {len(merged_refs)} 个元素"
    )

    return merged
