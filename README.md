# UI Automation Script Generation Agent 🚀

企业级 UI 自动化测试脚本生成 Agent。基于 **pytest + agent-browser + Page Object Model + tenacity + loguru** 自动生成标准化测试代码。

**v2.1 新增：** Git 前端代码拉取 + 静态元素分析 + 快照合并

---

## 快速开始

### 方式一：输入目录模式（推荐 🏆）

准备一个输入目录，然后用一条命令生成：

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 生成
python agent.py --input ./example_input --output ./my_project

# 3. 进入生成的项目，运行测试
cd ./my_project
pip install -r requirements.txt
pytest tests/ --html=reports/report.html --self-contained-html
```

输入目录结构：

```
my_test_input/
├── testcase.md            # 测试用例 (必需)
├── snapshot.json          # 动态快照 (可选)
├── git_config.yaml        # Git配置 (可选)
└── config/
    ├── accounts.yaml      # 账号信息
    ├── urls.yaml          # URL配置
    └── settings.yaml      # 运行配置
```

### 方式二：传统文件模式

```bash
python agent.py \
  -t test_case.md \
  -s snapshot.json \
  -c config.yaml \
  -o ./my_project
```

### 方式三：带 Git 静态分析

```bash
python agent.py \
  -t test_case.md \
  -s snapshot.json \
  -c config.yaml \
  --git-config git_config.yaml \
  -o ./my_project
```

Agent 会自动：
1. 📥 克隆/拉取你的前端代码仓库
2. 🔍 扫描 .vue / .jsx / .tsx / .html 文件中的元素
3. 🔗 与动态快照合并，提升覆盖率
4. 🏭 使用离线模板引擎一健生成完整测试项目

### 方式四：交互模式

```bash
python agent.py -i
```

---

## Git 静态分析功能详解

可以提取的元素类型：

| 源码特征 | 示例 | 提取结果 |
|---------|------|---------|
| `data-testid="addBtn"` | `<button data-testid="addBtn">新增</button>` | `role=button, name=addBtn` |
| `id="username"` | `<input id="username" />` | `role=generic, name=username` |
| 按钮文本 | `<button>新增</button>` | `role=button, name=新增` |
| 链接文本 | `<a href="/users">用户管理</a>` | `role=link, name=用户管理` |
| placeholder | `<input placeholder="请输入用户名">` | `role=textbox, name=输入框_请输入用户名` |
| aria-label | `<div aria-label="关闭">x</div>` | `role=generic, name=关闭` |

**优先级：** `data-testid` > `aria-label` > `id` > 按钮文本

---

## 参数说明

| 参数 | 缩写 | 说明 |
|------|------|------|
| `--input` | | 输入目录（内含 testcase.md, config/等） |
| `--test-case` | `-t` | 测试用例 Markdown 内容或文件路径 |
| `--snapshot` | `-s` | 页面快照 JSON 内容或文件路径 |
| `--config` | `-c` | 配置文件 YAML 路径或目录 |
| `--git-config` | | Git 仓库配置 YAML 文件路径 |
| `--no-git` | | 跳过 Git 拉取与静态分析 |
| `--output` | `-o` | 生成项目输出目录 (默认: generated_project) |
| `--interactive` | `-i` | 交互式输入模式 |
| `--validate-only` | | 仅验证输入不生成 |
| `--verbose` | `-v` | 详细日志 |

---

## 输出结构

```
generated_project/
├── conftest.py             # pytest fixture + 环境检查 + 报告配置
├── requirements.txt        # 依赖列表
├── check_env.py            # 环境版本扫描
├── .gitignore
├── config/
│   ├── accounts.yaml       # 测试账号配置（来自输入）
│   ├── urls.yaml           # URL 配置
│   └── settings.yaml       # 运行配置
├── pages/
│   ├── base_page.py        # 基类（重试/等待/截图/日志）
│   └── user_page.py        # 具体页面类（自动生成）
├── tests/
│   └── test_main.py        # 测试用例文件
└── reports/                # 执行后自动生成（报告、截图）
```

---

## 生成质量保障

| 要求 | 实现方式 |
|------|---------|
| ✅ **Page Object Model** | 页面类封装所有操作，测试层不直接操作浏览器 |
| ✅ **显式等待** | 每个断言前 `wait_for_selector` / `wait_for_text`，零 `time.sleep` |
| ✅ **@retry 重试** | 每个原子操作独立重试 3 次（tenacity） |
| ✅ **loguru 日志** | TRACE / STEP / CHECK / ERROR 四级日志 |
| ✅ **pytest-html 报告** | 自动生成 HTML 报告，失败截图嵌入 |
| ✅ **环境检查** | `check_env.py` + `conftest` 双重保障 |
| ✅ **截图命名规范** | `{操作}_{PASS/FAIL}_{时间戳}.png` |
| ✅ **动态数据** | `{random_name}`, `{timestamp}`, `{uuid}` 等占位符 |
| ✅ **场景上下文** | 跨步骤数据依赖传递（ScenarioContext） |
| ✅ **前端静态分析** | 从 .vue/.jsx/.tsx/.html 自动提取元素 |
| ✅ **快照合并** | 动态快照 + 静态分析结果融合去重 |
| ✅ **Git 集成** | 自动克隆/拉取前端仓库 |

---

## 常见问题

**Q: 没有动态快照（snapshot.json）可以吗？**
A: 可以。配置了 `git_config.yaml` 的话，Agent 会从前端代码中提取静态元素。但建议尽量提供动态快照（用 agent-browser 采集），准确度更高。

**Q: 生成的脚本运行时报找不到元素？**
A: 检查 `config/urls.yaml` 中的 URL 是否正确，或在 `settings.yaml` 中调大 `default_wait_timeout` 值。

**Q: 我的前端项目是 Angular / React / Vue？**
A: 都支持。Agent 扫描的是编译前的源文件（.vue, .jsx, .tsx, .html），与框架无关。

**Q: 生成的代码能在 CI 里用吗？**
A: 可以。`pytest --html=reports/report.html --self-contained-html` 生成单文件报告，适合 Jenkins/GitLab CI 归档。
