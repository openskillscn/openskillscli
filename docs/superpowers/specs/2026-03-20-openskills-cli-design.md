# OpenSkills CLI 设计文档

**日期：** 2026-03-20
**状态：** 已确认
**范围：** 客户端工具（安装脚本 + CLI），后端 API 接口预留

---

## 1. 项目概述

OpenSkills 是一个自主搭建的 Skills 分发平台工具，供 Claude Code 用户搜索、安装、发布和管理 skills。内容来源混合：自维护 + 聚合现有平台 + 社区贡献。

本阶段聚焦客户端工具：安装脚本和 `openskills` CLI，后端部署在阿里云，接口约定先行、实现待后续迭代。

---

## 2. 整体架构

### 项目目录结构

```
openskillsgli/
├── install.sh                  # 引导脚本（用户执行的入口）
├── cli/
│   ├── install.sh              # 内部安装器（从 tarball 中执行）
│   ├── skills_cli.py           # 主 CLI 脚本
│   ├── skills_upgrade.py       # 自升级 + skills 升级模块
│   ├── version.json            # {"version": "2026.3.20"}
│   ├── metadata.json           # 后端 API URLs 配置
│   └── skill/
│       ├── SKILL.md            # find-skills 默认 skill
│       └── SKILL.preference.md # 平台偏好 skill
└── scripts/
    └── release.sh              # 打包发布到阿里云 OSS 的脚本
```

### 安装流程

```
用户执行 curl -fsSL <OSS>/install.sh | bash
    ↓
引导脚本下载 latest.tar.gz（阿里云 OSS）
    ↓
解压，执行内部 cli/install.sh
    ↓
安装 CLI 文件到 ~/.openskills/
安装 wrapper 到 ~/.local/bin/openskills
安装 find-skills skill 到 Claude Code workspace（默认）
    ↓
提示用户检查 PATH
```

### 安装位置

| 内容 | 路径 |
|------|------|
| CLI 主目录 | `~/.openskills/` |
| 可执行 wrapper | `~/.local/bin/openskills` |
| Workspace skill（默认） | `./skills/find-skills/SKILL.md` |
| 全局 skill（`--global`） | `~/.claude/plugins/cache/find-skills/` |

---

## 3. CLI 命令设计

### 命令列表

```bash
openskills search <keyword>       # 搜索 skills
openskills install <slug>         # 安装 skill 到当前 workspace
openskills list                   # 列出已安装的 skills
openskills upgrade [slug]         # 升级某个或全部已安装 skills
openskills publish <path>         # 发布 skill（预留，后端未就绪时提示）
openskills self-upgrade           # 升级 CLI 本身
openskills version                # 显示版本号
```

### 安装脚本 Flags

```bash
curl ... | bash                           # 默认：CLI + workspace skill
curl ... | bash -s -- --cli-only          # 仅安装 CLI
curl ... | bash -s -- --skill-only        # 仅安装 workspace skill
curl ... | bash -s -- --no-skills         # 安装 CLI，跳过 skill
```

### Skill 安装逻辑

- `openskills install <slug>` 默认安装到**当前目录** `skills/<slug>/`（workspace 级）
- `openskills install <slug> --global` 安装到 `~/.claude/plugins/cache/<slug>/`
- 安装后写入 `.skills_lock.json` 记录版本，用于后续 upgrade

---

## 4. 后端 API 接口约定（预留）

### metadata.json 配置

```json
{
  "skills_index_url": "https://api.openskills.cn/skills.json",
  "skills_search_url": "https://api.openskills.cn/api/v1/search",
  "skills_download_url_template": "https://oss.openskills.cn/skills/{slug}.zip",
  "self_update_manifest_url": "https://oss.openskills.cn/version.json"
}
```

### 接口约定

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/v1/search?q=<keyword>` | GET | 返回 skill 列表：`slug, name, description, version` |
| `/api/v1/download?slug=<slug>` | GET | 返回 skill zip 或重定向到 OSS |
| `/skills.json` | GET | 全量 skills 索引（OSS 静态文件） |
| `/version.json` | GET | CLI 最新版本，用于自升级 |
| `/api/v1/publish` | POST | 发布 skill（预留） |

### Skill Zip 包格式

```
<slug>.zip
├── SKILL.md          # skill 主文件（必须）
├── config.json       # skill 元数据（可选）：name, version, update_url
└── _meta.json        # 平台元数据（安装时自动生成）
```

### 本地 Fallback

若搜索 API 不可达，自动降级到本地缓存的 `skills.json` 索引，并提示用户"使用本地缓存"。

---

## 5. 错误处理 & 升级机制

### 错误处理原则

| 场景 | 处理方式 |
|------|---------|
| 网络失败 | 降级到本地缓存索引，明确提示 |
| 安装失败 | 原子操作，失败时回滚（删除半安装目录） |
| Python 不可用 | `install.sh` 检测并给出明确错误和安装提示 |
| `~/.local/bin` 不在 PATH | 安装结束时检测并提示用户手动添加 |

### CLI 自升级机制

```
openskills self-upgrade
    ↓
拉取 /version.json → 比较版本号
    ↓（有新版本）
下载新 tarball → 解压到临时目录 → 替换 ~/.openskills/ 文件
    ↓
重新执行命令（re-exec）
```

- 每次运行 CLI 时**后台静默检查**新版本（超时 2 秒放弃），不阻塞主命令
- 检测到新版本时在输出末尾提示：`[openskills] 新版本可用: x.x.x，运行 openskills self-upgrade 升级`

### Skill 升级机制

- 每个已安装 skill 的 `config.json` 含 `update_url` 字段
- `openskills upgrade` 逐个检查远端版本，有更新则重新下载安装

---

## 6. 测试策略

### 测试范围

**CLI 单元测试**（Python `unittest`，无第三方依赖）：
- 搜索结果解析、版本号比较、slug 校验、URL 模板替换
- 本地 lockfile 读写、skill zip 解压逻辑

**安装脚本集成测试**（Bash + Docker）：
- 在干净 Linux 环境中执行 `install.sh`，验证文件落地位置
- 验证各 flag 组合：`--cli-only`、`--no-skills`、`--skill-only`
- 验证幂等性：重复安装不报错、不破坏已有数据

**CLI 集成测试**（本地 mock 服务器）：
- 用 Python `http.server` 起本地 HTTP 服务模拟后端
- 测试 `search`、`install`、`upgrade`、`self-upgrade` 完整流程

### 不在本阶段测试

- 真实后端 API（后端未实现）
- Windows 平台（先聚焦 macOS/Linux）
- `publish` 命令（预留接口）

---

## 7. 实现注意事项

以下细节在编码阶段需明确处理：

1. **并发锁**：`self-upgrade` 和 `install` 写文件时，通过 `~/.openskills/.lock` 文件防止并发操作损坏状态。

2. **`--skill-only` flag 行为**：若 CLI 尚未安装，`--skill-only` 仅安装 workspace skill，不报错、不强制安装 CLI，安装完成后提示"CLI 未安装，运行不带参数的安装命令可一并安装"。

3. **版本号比较**：版本格式为 `YYYY.M.D`（如 `2026.3.20`），比较时用 `tuple(int(x) for x in v.split('.'))` 而非字符串比较，避免 `2026.3.9 > 2026.3.20` 的错误。

4. **`_meta.json` 结构**：安装时自动生成，记录平台元数据：
   ```json
   {
     "slug": "example-skill",
     "installed_at": "2026-03-20T12:00:00Z",
     "installed_version": "1.0.0",
     "source_url": "https://oss.openskills.cn/skills/example-skill.zip"
   }
   ```

5. **后台版本检查线程模型**：使用 Python `threading.Thread(daemon=True)` 实现，主线程结束时自动回收，不阻塞 re-exec 路径。

---

## 8. 技术选型

| 组件 | 技术 |
|------|------|
| CLI 实现语言 | Python 3（无第三方依赖，标准库即可） |
| 安装脚本 | Bash（`set -euo pipefail`） |
| 存储/CDN | 阿里云 OSS |
| Skill 格式 | Markdown + frontmatter（兼容 Claude Code） |
| 测试框架 | Python `unittest` + Bash 脚本 |
| 打包 | `tar.gz`（`scripts/release.sh` 自动化） |
