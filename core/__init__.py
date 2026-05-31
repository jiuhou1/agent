"""
╔══════════════════════════════════════════════════════════════╗
║  UI Automation Script Generation Agent - Core Package      ║
║  UI 自动化测试脚本生成 Agent - 核心包入口                    ║
╚══════════════════════════════════════════════════════════════╝

本包包含 Agent 的核心引擎模块：
  - parser.py:     解析器 — 将 Markdown 测试用例和 JSON 页面快照解析为结构化数据
  - modeler.py:    POM建模器 — 将解析后的数据设计成 Page Object 模型
  - generator.py:  代码生成器 — 根据模型生成完整的 Python 测试项目文件
  - validator.py:  校验器 + 数据伪造器 + 场景上下文 — 配置校验、动态数据生成
  - git_utils.py:  Git工具模块 — 克隆前端仓库、静态元素提取、快照合并
"""
