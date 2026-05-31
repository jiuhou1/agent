#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║  UI Automation Script Generation Agent — CLI Entry Point       ║
║  UI 自动化测试脚本生成 Agent — 命令行入口                        ║
╚══════════════════════════════════════════════════════════════════╝

这个 Agent 可以将你的测试用例（Markdown）和页面快照（JSON）自动
生成为完整的 Python 自动化测试项目代码。

三种运行模式:
  1. --input 目录模式（推荐） — 准备好输入目录，一键生成
  2. -t/-s/-c 文件模式        — 分别指定测试用例/快照/配置
  3. -i 交互模式              — 按提示一步步输入

新特性（v2.1）:
  - --git-config: 关联前端仓库，自动提取页面元素
  - --no-git:     跳过 Git 步骤
  - 快照合并:     动态快照 + 静态分析自动融合
"""
import os
import sys
import json
import yaml
import argparse
import readline
from pathlib import Path
from typing import Optional, Dict, Any, List

# ── 添加 core 包路径 ─────────────────────────────────────────────────────────────
_THIS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_THIS_DIR))

from core.parser import MasterParser
from core.modeler import PageModeler
from core.validator import ConfigValidator, DataFaker
from core.generator import generate_project, CodeGenerator
from core.git_utils import ensure_git_repo, analyze_static_repo, merge_snapshots


# ── 启动横幅 ─────────────────────────────────────────────────────────────────────

BANNER = r"""
╔══════════════════════════════════════════════════════════════════╗
║     🤖 UI Automation Script Generation Agent v2.1               ║
║     + Git拉取 · 前端源码静态元素分析 · 快照合并                 ║
║     pytest + POM + tenacity + loguru                            ║
╚══════════════════════════════════════════════════════════════════╝
"""


# ════════════════════════════════════════════════════════════════════════════════
# CLI 参数解析
# ════════════════════════════════════════════════════════════════════════════════

def build_parser() -> argparse.ArgumentParser:
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(
        description="Generate UI automation test scripts from test cases and page snapshots.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # 🔥 推荐: 输入目录模式
  python agent.py --input ./my_test_input --output ./my_project

  # 传统文件模式 + Git静态分析
  python agent.py -t test_case.md -s snapshot.json -c config.yaml --git-config git_config.yaml

  # 交互模式（新手友好）
  python agent.py -i

  # 仅验证输入格式
  python agent.py -t test_case.md -s snapshot.json --validate-only
        """,
    )

    # ── 输入目录模式 ────────────────────────────────────────────────────────
    parser.add_argument(
        "--input",
        help="输入目录（内含 testcase.md, config/, 可选 snapshot.json, git_config.yaml）"
    )

    # ── 传统文件模式 ────────────────────────────────────────────────────────
    parser.add_argument("-t", "--test-case", help="测试用例 Markdown 文件或内联文本")
    parser.add_argument("-s", "--snapshot", help="页面快照 JSON 文件或内联 JSON")
    parser.add_argument("-c", "--config", help="配置文件 YAML 路径或目录")

    # ── Git 静态分析 ────────────────────────────────────────────────────────
    parser.add_argument(
        "--git-config",
        help="Git 配置文件路径（YAML），配置后自动拉取前端代码并提取静态元素"
    )
    parser.add_argument(
        "--no-git", action="store_true",
        help="跳过 Git 拉取与静态分析"
    )

    # ── 输出设置 ────────────────────────────────────────────────────────────
    parser.add_argument(
        "-o", "--output", default="generated_project",
        help="输出目录 (默认: generated_project)"
    )

    # ── 模式切换 ────────────────────────────────────────────────────────────
    parser.add_argument("-i", "--interactive", action="store_true", help="交互模式")
    parser.add_argument("--validate-only", action="store_true", help="仅验证输入，不生成代码")
    parser.add_argument("-v", "--verbose", action="store_true", help="详细日志")

    return parser


# ════════════════════════════════════════════════════════════════════════════════
# 输入加载器
# ════════════════════════════════════════════════════════════════════════════════

def load_input(path_or_text: str) -> str:
    """
    加载输入内容。如果参数是文件路径则读取文件，否则作为内联文本返回。

    参数:
        path_or_text: 文件路径或直接文本

    返回:
        文本内容
    """
    path = Path(path_or_text)
    if path.exists() and path.is_file():
        return path.read_text(encoding="utf-8")
    return path_or_text


def load_json_input(path_or_json: str) -> Any:
    """
    加载 JSON。如果参数是文件路径则读取文件，否则解析内联 JSON。

    参数:
        path_or_json: JSON 文件路径或内联 JSON 字符串

    返回:
        解析后的 Python 对象（通常为 dict）
    """
    path = Path(path_or_json)
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    try:
        return json.loads(path_or_json)
    except json.JSONDecodeError:
        raise ValueError(f"输入不是有效的 JSON 也不是存在的文件: {path_or_json[:60]}...")


def load_yaml_input(path_or_yaml: str) -> Dict[str, Any]:
    """
    加载 YAML。如果参数是文件路径则读取文件，否则解析内联 YAML。

    参数:
        path_or_yaml: YAML 文件路径或内联 YAML 字符串

    返回:
        解析后的字典
    """
    path = Path(path_or_yaml)
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    try:
        return yaml.safe_load(path_or_yaml) or {}
    except yaml.YAMLError:
        raise ValueError(f"输入不是有效的 YAML: {path_or_yaml[:60]}...")


# ════════════════════════════════════════════════════════════════════════════════
# 输入目录模式
# ════════════════════════════════════════════════════════════════════════════════

def load_from_input_dir(input_dir: str) -> Dict[str, Any]:
    """
    从输入目录加载所有输入文件。

    预期的目录结构:
        input_dir/
        ├── testcase.md           (必需)   — 测试用例 Markdown
        ├── snapshot.json         (可选)   — 动态页面快照
        ├── git_config.yaml       (可选)   — Git 仓库配置
        └── config/               (可选)
            ├── accounts.yaml              — 测试账号
            ├── urls.yaml                  — URL 配置
            └── settings.yaml              — 运行设置

    参数:
        input_dir: 输入目录路径

    返回:
        {
            "test_case":  "文本内容",
            "snapshot":   {...} 或 None,
            "git_config": Path 或 None,
            "config_dir": Path 或 None,
        }
    """
    base = Path(input_dir)
    if not base.exists():
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    result = {"test_case": None, "snapshot": None, "git_config": None, "config_dir": None}

    # 测试用例（必需）
    tc_path = base / "testcase.md"
    if tc_path.exists():
        result["test_case"] = tc_path.read_text(encoding="utf-8")
        print(f"📋 已加载测试用例: {tc_path}")
    else:
        tc_path = base / "testcase.txt"
        if tc_path.exists():
            result["test_case"] = tc_path.read_text(encoding="utf-8")
            print(f"📋 已加载测试用例: {tc_path}")

    # 动态快照（可选）
    snap_path = base / "snapshot.json"
    if snap_path.exists():
        with open(snap_path, "r", encoding="utf-8") as f:
            result["snapshot"] = json.load(f)
        print(f"📄 已加载动态快照: {snap_path} ({len(result['snapshot'].get('refs', {}))} 个元素)")

    # Git 配置（可选）
    git_path = base / "git_config.yaml"
    if git_path.exists():
        result["git_config"] = git_path
        print(f"🔧 已加载 Git 配置: {git_path}")

    # 配置目录（可选）
    config_dir = base / "config"
    if config_dir.exists():
        result["config_dir"] = config_dir
        print(f"⚙️  已加载配置目录: {config_dir}")

    return result


def load_config_from_dir(config_dir: Path) -> Dict[str, Any]:
    """
    从配置目录加载 accounts.yaml / urls.yaml / settings.yaml。

    参数:
        config_dir: 包含配置文件的目录

    返回:
        合并后的配置字典
    """
    config = {
        "settings": {"browser": "chromium", "timeout": 10, "headless": True},
        "urls": {},
        "accounts": {},
    }
    for fname, key in [
        ("accounts.yaml", "accounts"),
        ("urls.yaml", "urls"),
        ("settings.yaml", "settings"),
    ]:
        fpath = config_dir / fname
        if fpath.exists():
            with open(fpath, "r", encoding="utf-8") as f:
                config[key] = yaml.safe_load(f) or config[key]
    return config


# ════════════════════════════════════════════════════════════════════════════════
# 交互模式
# ════════════════════════════════════════════════════════════════════════════════

def interactive_mode():
    """
    交互模式 — 引导用户逐步输入信息。

    用户按提示依次输入:
      1. 测试用例 Markdown（Ctrl+D 结束）
      2. 页面快照 JSON（或回车跳过）
      3. Git 仓库 URL（可选）
      4. 输出目录

    返回:
        (test_case, snapshot, git_config, output_dir)
    """
    print(BANNER)
    print("🧑‍💻 交互模式 — 请按提示输入:\n")

    # ── 步骤 1: 测试用例 ──────────────────────────────────────────────────
    print("━" * 50)
    print("📋 步骤 1/3: 输入测试用例 (Markdown)")
    print("   输入空行 + Ctrl-D 结束")
    print("━" * 50)
    tc_lines = []
    try:
        while True:
            line = input()
            tc_lines.append(line)
    except EOFError:
        pass
    test_case = '\n'.join(tc_lines)
    if not test_case.strip():
        # 默认示例
        test_case = """## 用例: 新增用户

前置条件：已登录系统

步骤：
1. 点击【新增】按钮
2. 在【用户名】输入框填入 user_{random_name}
3. 点击【保存】按钮

预期结果：页面显示"保存成功"
"""
        print("   (使用默认示例用例)")

    # ── 步骤 2: 页面快照 ──────────────────────────────────────────────────
    print("\n" + "━" * 50)
    print("📄 步骤 2/3: 输入页面快照 JSON")
    print("   直接回车跳过（使用示例）")
    print("━" * 50)
    snap_input = input("> ").strip()
    snapshot = None
    if snap_input:
        try:
            snapshot = json.loads(snap_input)
        except json.JSONDecodeError:
            print("⚠️  JSON 解析失败，跳过")
    if not snapshot:
        snapshot = {
            "refs": {
                "e1": {"role": "button", "name": "新增"},
                "e2": {"role": "textbox", "name": "用户名"},
                "e3": {"role": "button", "name": "保存"},
            },
            "url": "http://test.com/user",
        }

    # ── 步骤 3: Git 仓库（可选） ──────────────────────────────────────────
    print("\n" + "━" * 50)
    print("⚙️   步骤 3/3: Git 仓库 URL（可选，用于静态分析）")
    print("   直接回车跳过")
    print("━" * 50)
    git_url = input("Git repo URL: ").strip()
    git_config = None
    if git_url:
        git_config = {"repo_url": git_url, "branch": "main", "local_path": "./frontend_repo"}

    # ── 输出目录 ──────────────────────────────────────────────────────────
    print("\n" + "━" * 50)
    output_dir = input("输出目录 (默认: generated_project): ").strip() or "generated_project"
    print("━" * 50)

    return test_case, snapshot, git_config, output_dir


# ════════════════════════════════════════════════════════════════════════════════
# 报告输出
# ════════════════════════════════════════════════════════════════════════════════

def print_report(result: Dict[str, Any]):
    """
    打印格式化的生成报告。

    报告内容:
      - 输入验证结果
      - 警告信息（如果有）
      - 生成的文件列表
      - 摘要信息
    """
    print("\n" + "=" * 60)
    print("📊 生成报告")
    print("=" * 60)

    validation = result.get("validation", {})
    status_icon = "✅" if all(validation.values()) else "⚠️ "
    print(f"\n{status_icon} 输入验证:")
    for k, v in validation.items():
        print(f"    {k}: {'✅通过' if v else '⚠️ 有警告'}")

    warnings = result.get("warnings", [])
    if warnings:
        print(f"\n⚠️  警告 ({len(warnings)} 条):")
        for w in warnings[:10]:
            print(f"    • {w}")
        if len(warnings) > 10:
            print(f"    ... 还有 {len(warnings)-10} 条")

    files = result.get("files", [])
    print(f"\n📁 生成文件 ({len(files)} 个):")
    for f in sorted(files):
        print(f"    📄 {f}")

    print(f"\n📂 输出目录: {result.get('output_dir', 'N/A')}")
    print(f"\n{result.get('summary', '')}")
    print("=" * 60)


# ════════════════════════════════════════════════════════════════════════════════
# 主流程
# ════════════════════════════════════════════════════════════════════════════════

def main():
    """程序主入口。"""
    parser = build_parser()
    args = parser.parse_args()

    print(BANNER)

    # ── 交互模式 ────────────────────────────────────────────────────────────
    if args.interactive:
        test_case, snapshot, git_config, output_dir = interactive_mode()
        return _run(test_case, snapshot, git_config, output_dir, args)

    # ── 输入目录模式（推荐） ─────────────────────────────────────────────────
    if args.input:
        inputs = load_from_input_dir(args.input)

        if not inputs["test_case"]:
            print("❌ 输入目录中未找到 testcase.md")
            sys.exit(1)

        # 加载配置
        config = load_config_from_dir(inputs["config_dir"]) if inputs["config_dir"] else {
            "settings": {"browser": "chromium", "timeout": 10, "headless": True},
            "urls": {}, "accounts": {},
        }

        # Git 静态分析
        git_config = inputs.get("git_config")
        snapshot = inputs.get("snapshot")

        if git_config and not args.no_git:
            try:
                cfg = load_yaml_input(str(git_config))
                repo_path = ensure_git_repo(
                    repo_url=cfg["repo_url"],
                    branch=cfg.get("branch", "main"),
                    local_path=cfg.get("local_path", "./frontend_repo"),
                )
                static_snapshot = analyze_static_repo(repo_path)
                snapshot = merge_snapshots(snapshot, static_snapshot)
                print(f"📸 最终快照: {len(snapshot['refs'])} 个元素")
            except Exception as e:
                print(f"⚠️  Git 静态分析失败: {e}")
                if not snapshot:
                    print("❌ 无可用快照，退出")
                    sys.exit(1)
        elif not snapshot:
            print("⚠️  没有动态快照且未启用 Git 分析，使用空快照")
            snapshot = {"refs": {}, "url": ""}

        return _run(inputs["test_case"], snapshot, config, args.output, args)

    # ── 传统文件模式 ────────────────────────────────────────────────────────
    if not args.test_case:
        parser.print_help()
        print("\n❌ 请提供测试用例 (-t) 或使用 --input 目录模式或 -i 交互模式")
        sys.exit(1)

    # 加载测试用例
    test_case = load_input(args.test_case)
    print(f"📋 已加载测试用例 ({len(test_case)} 字符)")

    # 加载动态快照
    snapshot = {"refs": {}, "url": ""}
    if args.snapshot:
        snapshot = load_json_input(args.snapshot)
        print(f"📄 已加载动态快照 ({len(snapshot.get('refs', {}))} 个元素)")

    # 加载配置
    config = {
        "settings": {"browser": "chromium", "timeout": 10, "headless": True},
        "urls": {}, "accounts": {},
    }
    if args.config:
        config_path = Path(args.config)
        if config_path.is_dir():
            config = load_config_from_dir(config_path)
        else:
            config = load_yaml_input(args.config)
        print(f"⚙️  已加载配置")

    # Git 静态分析
    if args.git_config and not args.no_git:
        try:
            cfg = load_yaml_input(args.git_config)
            repo_path = ensure_git_repo(
                repo_url=cfg["repo_url"],
                branch=cfg.get("branch", "main"),
                local_path=cfg.get("local_path", "./frontend_repo"),
            )
            static_snapshot = analyze_static_repo(repo_path)
            snapshot = merge_snapshots(snapshot, static_snapshot)
            print(f"📸 最终快照: {len(snapshot['refs'])} 个元素")
        except Exception as e:
            print(f"⚠️  Git 静态分析失败: {e}")

    return _run(test_case, snapshot, config, args.output, args)


def _run(
    test_case: str,
    snapshot: Dict[str, Any],
    config: Dict[str, Any],
    output_dir: str,
    args: argparse.Namespace,
):
    """
    统一的执行入口 — 三种模式最终都汇聚到这里。

    流程:
      1. 如果 --validate-only，只验证不生成
      2. 否则调用 generate_project() 生成完整项目

    参数:
        test_case:  测试用例文本
        snapshot:   页面快照数据
        config:     配置数据
        output_dir: 输出目录
        args:       命令行参数（用于读取 --validate-only 等标志）
    """
    # ── 仅验证模式 ──────────────────────────────────────────────────────────
    if getattr(args, 'validate_only', False):
        print("\n🔍 仅验证模式，不生成代码")
        parse_result = MasterParser.parse_all(test_case, snapshot, config)
        print(f"\n解析完成:")
        print(f"  用例标题: {parse_result.test_case.title}")
        print(f"  步骤数量: {len(parse_result.test_case.steps)}")
        print(f"  页面快照: {len(parse_result.page_snapshots)} 个")
        print(f"  警告: {len(parse_result.warnings)} 条")
        sys.exit(0)

    # ── 生成项目 ────────────────────────────────────────────────────────────
    try:
        result = generate_project(
            test_case_text=test_case,
            page_snapshot_data=snapshot,
            config_data=config,
            output_dir=output_dir,
        )
        print_report(result)
    except Exception as e:
        print(f"\n❌ 生成失败: {e}")
        if getattr(args, 'verbose', False):
            import traceback
            traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
