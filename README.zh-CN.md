# uv-ncu

[![CI](https://github.com/dalasi-huang/uv-ncu/actions/workflows/ci.yml/badge.svg)](https://github.com/dalasi-huang/uv-ncu/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**[`uv`](https://github.com/astral-sh/uv) 生态的 `npm-check-updates`（`ncu`）** —— 检测并交互式升级 `pyproject.toml` 中的依赖版本范围，**完整保留你的注释、引号与排版格式**。

[English README](README.md)

<p align="center">
  <img src="assets/demo.svg" alt="uv-ncu terminal demo" width="760">
</p>

## 为什么做这个工具？

`uv lock --upgrade` 只会更新 `uv.lock`，不会顺带提升 `pyproject.toml` 里声明的依赖版本下限（社区高赞需求 [astral-sh/uv#6794](https://github.com/astral-sh/uv/issues/6794)）。`uv-ncu` 补齐了这一步，提供和前端 `ncu` 一样顺手的体验：

- **外科手术式无损改写**：只替换 `pyproject.toml` 里的版本号字符串，行内 `# 注释`、单/双引号、缩进和无关配置段原封不动。
- **零外部运行依赖**：Python 3.11+ 纯标准库实现（仅 Python 3.10 按条件引入 `tomli`），秒级启动。
- **完整覆盖 `uv` 依赖写法**：支持 `[project.dependencies]`、`[project.optional-dependencies]`、PEP 735 `[dependency-groups]`、旧版 `[tool.uv.dev-dependencies]`，以及 `[tool.uv.workspace]` 多包工作区。
- **安全可控的升级策略**：按 `patch` / `minor` / `major` 彩色区分风险；支持 `-t minor` / `-t patch`、供应链冷却期 `--cooldown DAYS`，以及自动过滤不兼容项目 `requires-python` 的版本。
- **支持国内镜像与私有源**：原生支持 PyPI JSON API 及 PEP 691 Simple API（自动读取 `--index-url`、`UV_DEFAULT_INDEX` 或 `[tool.uv.index]`）。
- **一键联动与 CI 友好**：`--sync` / `--lock` 改完自动跑 `uv`；`--check` 可直接接入 CI 检测过时依赖；`--json` 方便脚本与 AI Agent 调用。

## 快速上手

无需安装，直接用 `uvx` 运行：

```bash
# 1. 只读预览可升级依赖（不修改任何文件）
uvx --from git+https://github.com/dalasi-huang/uv-ncu uv-ncu

# 2. 交互式勾选要升级的包
uvx --from git+https://github.com/dalasi-huang/uv-ncu uv-ncu -i

# 3. 只升级非破坏性版本（minor + patch），并自动执行 uv sync
uvx --from git+https://github.com/dalasi-huang/uv-ncu uv-ncu -u -t minor --sync
```

或者安装为全局命令行工具：

```bash
uv tool install git+https://github.com/dalasi-huang/uv-ncu
uv-ncu
```

## 常用示例

```bash
# 仅升级 patch 版本，并跳过发布不足 7 天的新版本（供应链防投毒冷却期）
uv-ncu -u -t patch --cooldown 7

# 扫描整个 [tool.uv.workspace] 工作区内的全部子包
uv-ncu -w

# 使用清华镜像源加速查询
uv-ncu --index-url https://pypi.tuna.tsinghua.edu.cn/simple

# 按包名通配符或依赖组过滤
uv-ncu --filter "fastapi*" --group dev

# 输出 JSON 或在 CI 中检查（存在可升级依赖时退出码为 1）
uv-ncu --json
uv-ncu --check
```

## 参与贡献

欢迎提 Issue 与 PR！请查看 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 开源协议

[MIT](LICENSE) © dalasi-huang
