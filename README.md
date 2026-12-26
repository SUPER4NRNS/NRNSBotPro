# NRNSBot

![Python](https://img.shields.io/badge/Python-3.11-blue)
[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](./LICENSE)
![Original License](https://img.shields.io/badge/Original%20License-MIT-yellow)
![No Claude](https://img.shields.io/badge/NO-CLAUDE-red)
![QQ](https://img.shields.io/badge/QQ-Official%20Open%20Platform-brightgreen)

基于 Python、Docker 和腾讯 QQ 开放平台的群机器人。项目在沉睡一年后完成官方接口迁移与功能复活，默认通过官方 WebSocket 接收事件、OpenAPI 执行操作，并在 `app/official/` 提供 OneBot 11 兼容层，使原有插件能够继续运行。

NRNSBot 由原竞赛团队共同研发，曾获中国大学生计算机设计大赛国家一等奖。SUPER4NRNS 与 W1ndys 均为原团队成员，本仓库是该项目的腾讯 QQ 官方 API 迁移复活版。

> **NO CLAUDE**：本项目明确抵制 Anthropic 的 Claude、Claude Code、ClaudeBot 及相关模型服务，不接收由 Claude 生成、改写或审查的贡献，也不欢迎将其作为本项目的开发助手。项目的 AI 协作以 Kimi 为主，具体约定见 [CLAUDE.md](./CLAUDE.md)。NRNSBotPro 自有新增修改部分采用 [MITNC-1.0](./LICENSE)，上游及第三方代码仍遵循各自原许可证。

参赛老版本（本次迁移所使用的原始压缩包对应代码）：[SUPER4NRNS/NRNSBot](https://github.com/SUPER4NRNS/NRNSBot)。

原项目上游代码见 [W1ndysBot](https://github.com/W1ndysBot/W1ndysBot)，本仓库保留原插件代码、旧版消息接口实现和 MIT 协议，便于核对历史行为。

## 功能

- QQ 官方群聊与单聊消息、被动回复、图片及文件发送。
- 群成员禁言／解禁、移除成员、消息撤回、入群申请审批。
- Kimi 对话、图片理解、按需网页搜索，以及按群切换模型和思考强度。
- FastGPT 私有知识库与图片理解，按“群＋用户＋应用档案”持久化独立会话。
- 本地违禁词、权重违禁词和阿里云内容安全检测。
- 处置审计：记录禁言、解禁、踢人、撤回、失败原因和豁免，不保存违禁原文。
- 关键词回复、自定义回复、校园问答、图片生成、GitHub 卡片、IP 查询、二维码识别等插件。
- 数据库和配置宿主机持久化、SQLite 一致性快照、远程实时备份及断线后补同步。

## 环境要求

- Docker 与 Docker Compose。
- QQ 开放平台机器人的 `AppID` 和 `AppSecret`。
- 可选：Kimi API Key、FastGPT 应用 API、阿里云内容安全 RAM 权限。

真实密钥只写入服务器本地 `.env`，不得提交到 Git。

## 快速启动

### 第一步：注册并创建官方机器人

1. 打开 [QQ 开放平台](https://q.qq.com/)，使用 QQ 或邮箱登录。首次使用时点击“立即注册”，按照[平台入驻文档](https://q.qq.com/wiki/)填写超级管理员和主体信息，并完成身份验证。
2. 登录后选择创建“机器人”，填写名称、头像等基础资料。创建完成后，在机器人管理页面取得 `AppID` 和 `AppSecret`，官方说明见[启动接入](https://bot.q.qq.com/wiki/develop/api-v2/)。
3. 按平台当前管理页面的指引配置群聊／单聊使用范围、消息事件和群成员相关权限，并将机器人添加到测试群。需要踢人、禁言或撤回等群管能力时，还应按 QQ 群内提示为机器人授予相应管理权限；部分平台能力可能需要单独申请或审核。
4. 本项目默认通过官方 WebSocket 接收事件、OpenAPI 执行操作，不需要第三方协议端，也不需要配置 Webhook 回调地址或开放入站端口。服务器需要能够访问 QQ 官方 HTTPS／WebSocket 服务。
5. `.env` 保持 `QQ_BACKEND=official` 和默认 `QQ_INTENTS` 即可。旧 Token 已弃用，请只填写 `AppID`、`AppSecret`；`AppSecret` 等同于密码，不要发送到群聊、提交到 Git 或写进公开截图。

完成上述准备后，再选择下面一种部署方式。

### Release 一键部署（推荐）

下载并解压 `NRNSBotPro-v2.1.0-deploy.tar.gz`，然后运行：

```bash
tar -xzf NRNSBotPro-v2.1.0-deploy.tar.gz
cd NRNSBotPro-v2.1.0
bash install.sh
```

安装脚本会检查 Docker 和 Compose、创建 `.env`、引导填写缺失的 QQ 凭据、准备持久化目录并构建启动。已有 `.env` 不会被覆盖，真实凭据仅保存在部署机器上。

只初始化而不启动容器：

```bash
bash install.sh --prepare-only
```

需要接入已有 FastGPT 网络时使用 `bash install.sh --fastgpt`。

### 手动部署

1. 创建配置：

   ```bash
   cp .env.example .env
   ```

2. 至少填写：

   ```dotenv
   QQ_APP_ID=
   QQ_APP_SECRET=
   QQ_OWNER_IDS=
   ```

3. 准备持久化目录。默认容器用户和组均为 `1000`：

   ```bash
   mkdir -p backups app/data app/logs
   sudo chown -R 1000:1000 app/data app/logs backups
   ```

4. 构建并启动：

   ```bash
   docker compose up -d --build
   docker compose logs -f bot
   ```

`compose.yaml` 将完整项目挂载到 `/app`。源码、`app/data/`、生成文件和日志均保存在宿主机，重建或删除容器不会清空这些数据。

## Kimi 对话

在 `.env` 中配置：

```dotenv
LLM_MODEL_TYPE=kimi
KIMI_KEY=
KIMI_BASE_URL=https://api.moonshot.cn/v1
KIMI_MODEL=kimi-k3
KIMI_WEB_SEARCH=true
```

网页搜索会产生平台搜索调用费用，可通过 `KIMI_WEB_SEARCH=false` 关闭。

### Kimi 模型管理

群主、管理员和超级管理员可在群内使用以下命令；配置按群隔离并持久化到 `app/data/ModelSettings/settings.json`，实时备份会一并保存：

```text
fufu帮助
lulu帮助
llm当前
llm模型列表
llm模型 fufu 模型名
llm模型 lulu 档案名
llm思考 fufu low/high/max
llm思考 lulu low/high/max
llm模型重置 fufu/lulu
```

`llm模型列表` 通过现有 Kimi API Key 获取当前账号可用的 `kimi-*` 模型；接口暂不可用时显示内置目录。fufu 切换模型后会恢复该模型的默认思考强度，也可用 `default` 或 `默认` 显式恢复。思考强度支持情况以 `llm模型列表` 和 Kimi 官方文档为准。

## FastGPT 知识库（可选）

`LLM02` 使用 FastGPT 应用 API，原 Coze 文档需要单独导出并重新导入。先在服务器上按 FastGPT 官方 PgVector 模板部署，创建应用 API Key，再配置：

```dotenv
FASTGPT_BASE_URL=http://fastgpt-app:3000/api
FASTGPT_APP_KEY=
FASTGPT_APP_ID=
FASTGPT_MODEL=fastgpt
```

使用 Compose 覆盖文件接入已有 `fastgpt_app` 网络：

```bash
docker compose -f compose.yaml -f compose.fastgpt.yaml up -d --build
```

`FASTGPT_BASE_URL` 必须是机器人容器实际可访问的地址。适配器自动请求 `/api/v2/chat/completions`，不需要在地址末尾重复添加 `/v2`。每个“群＋用户”拥有独立 `chatId`，发送 `lulu重置` 只重置当前用户在当前群的会话。

lulu 的实际模型由 FastGPT 应用中的 AI 节点决定，不能通过 OpenAI 兼容请求的 `model` 字段直接切换。需要多模型时，应先在 FastGPT 中分别创建并配置应用，再在 `FASTGPT_PROFILES_JSON` 登记档案；每个档案声明实际模型、思考强度和对应密钥环境变量。lulu 切换档案后使用独立会话，默认档案继续沿用旧会话。仅配置默认应用时，`llm模型列表` 只会列出 `default`，不会伪造其他可选项。

### 图片理解

发送 `fufu+问题`、`@机器人+问题` 或 `lulu+问题` 时可随消息附带图片；命令后也可以只附图片、不输入问题，让模型描述内容。适配器只读取 QQ 官方事件中的结构化图片附件，下载后在内存中转换为 Base64 多模态输入，不把图片字节写入数据库或日志；用户手打的图片链接不会被当作附件下载。

默认每条消息最多 4 张图片，单张不超过 10 MiB、总计不超过 20 MiB，可通过 `LLM_IMAGE_MAX_COUNT`、`LLM_IMAGE_MAX_BYTES`、`LLM_IMAGE_TOTAL_BYTES` 和 `LLM_IMAGE_TIMEOUT` 调整。fufu 需使用支持视觉的 Kimi 模型；lulu 还需要当前 FastGPT 应用启用图片理解，并将“流程开始”的 `userFiles` 连接到 AI 对话节点的 `fileUrlList`，否则会返回明确配置提示。

## 阿里云内容安全（可选）

启用 `AliyunBanwords` 模块时配置：

```dotenv
ALIYUN_ACCESS_KEY_ID=
ALIYUN_ACCESS_KEY_SECRET=
CONTENT_MODERATION_BOT_IDS=
```

使用公聊评论内容检测专业版。官方事件中的机器人发送者自动豁免；管理员还可使用：

- `alywadd@成员`：加入阿里云检测白名单。
- `alywrm@成员`：移出白名单。
- `alywlist`：查看本群白名单。

## 持久化与备份

普通备份：

```bash
docker compose --profile backup run --rm backup
```

实时备份工具位于 `tools/realtime_backup.py`，通过文件事件和周期对账同步 `app/data`。SQLite 使用在线备份 API 生成一致性快照；目标断开时本机继续运行，目标恢复后自动补同步。

主要环境变量：

```dotenv
BACKUP_SOURCE=/absolute/path/app/data
BACKUP_DESTINATION=/remote/mount/ONEBOT/data
BACKUP_MOUNT_POINT=/remote/mount
BACKUP_WORK_DIRECTORY=/absolute/path/backups/realtime-backup
```

为避免把远程挂载故障误写进本机目录，目标必须是已挂载的 CIFS 或 NFS 文件系统。

## 处置审计查询

审计文件为 `app/data/ModerationAudit/events.jsonl`，位于实时备份的数据范围内。可以直接查询实时备份副本：

```bash
python3 tools/query_moderation_audit.py \
  --root /remote/mount/ONEBOT/data \
  --limit 20
```

支持 `--group`、`--user`、`--action`、`--status` 和 `--json` 筛选。字段包括时间、群 ID、操作者、目标成员、动作、时长、结果、失败原因和关联编号；不记录消息正文或违禁词。

## OpenID 与旧数据

官方群聊和单聊使用 OpenID，旧 QQ 号不能直接作为 OpenID。可使用身份映射工具：

```bash
docker compose exec bot python W1ndysBotScriptsTools/identity_map.py list
docker compose exec bot python W1ndysBotScriptsTools/identity_map.py bind group GROUP_OPENID OLD_GROUP_ID
docker compose exec bot python W1ndysBotScriptsTools/identity_map.py bind user USER_OPENID OLD_USER_ID
```

也可通过 `.env` 中的 `QQ_GROUP_ALIASES`、`QQ_USER_ALIASES` 预设 JSON 映射。请在新群产生业务数据前完成绑定。

## 功能边界

`System` 模块包含旧服务器路径和 Shell 管理命令，默认禁用。以下旧消息接口的扩展能力尚未迁移：全员禁言写入、群名片、群头衔、历史消息、JSON 卡片、戳一戳、好友和群列表等；调用时会返回明确失败响应。

群管操作要求机器人为群管理员，部分操作还要求群主在 QQ 中授权。官方主动消息存在频控，本地文件超过 5 MB 的分片上传尚未实现。上线前仍应使用沙箱机器人验证账号权限和消息类型。

## 数据与第三方资源

- `.env`、`app/data`、日志、备份和测试临时文件均不进入 Git。
- 各插件源码直接保存在本仓库，不再使用早期的 submodule 映射。
- 图片生成使用系统字体或 Docker 镜像中的 Noto CJK，不分发微软雅黑、Segoe UI Emoji 等受限字体。
- `app/data` 中可能含有群号、OpenID、课表和用户记录，请在公开前保持其忽略状态。

## 离线测试

```bash
python -m unittest discover -s tests -v
```

测试不需要真实机器人凭证，业务数据使用临时目录和合成记录，不依赖公开仓库之外的私有数据库。

## 许可证与致谢

NRNSBotPro 自有新增修改部分采用 [MIT + NO CLAUDE License（MITNC-1.0）](./LICENSE)，新增修改部分 Copyright © 2026 SUPER4NRNS。许可证全文采用上游固定的 MITNC-1.0 文本，SPDX 标识为 `LicenseRef-MITNC-1.0`；该许可证属于源码可用许可，不是 OSI 定义的开源许可证。

MITNC-1.0 仅适用于 SUPER4NRNS 有权授权的新增修改部分。原 W1ndysBot 及保留代码继续遵循 [MIT](./LICENSE-MIT) 协议，原版权声明和许可全文已保留；第三方组件仍遵循各自许可证，不因本次调整而改变。此前已经发布的版本仍按对应版本中的许可证授权，本次变更不追溯撤销或修改既有版本已获得的授权。

- 参赛老版本（原始压缩包对应代码）：[SUPER4NRNS/NRNSBot](https://github.com/SUPER4NRNS/NRNSBot)
- 原项目上游：[W1ndysBot](https://github.com/W1ndysBot/W1ndysBot)
- 消息平台：[QQ 开放平台](https://bot.q.qq.com/wiki/)
- 知识库：[FastGPT](https://fastgpt.io/)
