#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PREPARE_ONLY=0
USE_FASTGPT=0

log() {
    printf '[NRNSBotPro] %s\n' "$*"
}

fail() {
    printf '[NRNSBotPro] 错误：%s\n' "$*" >&2
    exit 1
}

usage() {
    cat <<'EOF'
用法：bash install.sh [选项]

选项：
  --prepare-only  只生成配置并准备持久化目录，不构建或启动容器
  --fastgpt       同时加载 compose.fastgpt.yaml，接入已有 fastgpt_app 网络
  -h, --help      显示帮助

正常部署需要预先安装并启动 Docker，且当前用户有权使用 Docker。
EOF
}

while (($#)); do
    case "$1" in
        --prepare-only) PREPARE_ONLY=1 ;;
        --fastgpt) USE_FASTGPT=1 ;;
        -h|--help) usage; exit 0 ;;
        *) fail "未知参数：$1" ;;
    esac
    shift
done

[[ -f compose.yaml && -f Dockerfile && -f .env.example ]] || \
    fail "部署文件不完整，请重新解压完整的一键部署包。"
command -v docker >/dev/null 2>&1 || fail "未找到 Docker，请先安装 Docker。"
docker compose version >/dev/null 2>&1 || fail "未找到 Docker Compose 插件。"
docker info >/dev/null 2>&1 || fail "Docker 未启动，或当前用户没有 Docker 访问权限。"

if [[ ! -f .env ]]; then
    cp .env.example .env
    log "已从 .env.example 创建 .env。"
fi
chmod 600 .env || fail "无法保护 .env 文件权限。"

get_env() {
    local key="$1"
    sed -n -e 's/\r$//' -e "s/^${key}=//p" .env | tail -n 1
}

set_env() {
    local key="$1"
    local value="$2"
    local escaped="${value//\\/\\\\}"
    escaped="${escaped//&/\\&}"
    escaped="${escaped//|/\\|}"
    if grep -q "^${key}=" .env; then
        sed -i "s|^${key}=.*|${key}=${escaped}|" .env
    else
        printf '%s=%s\n' "$key" "$value" >> .env
    fi
}

app_id="$(get_env QQ_APP_ID)"
app_secret="$(get_env QQ_APP_SECRET)"

if [[ -z "$app_id" && -t 0 ]]; then
    read -r -p "请输入 QQ 机器人 AppID：" app_id
fi
if [[ -z "$app_secret" && -t 0 ]]; then
    read -r -s -p "请输入 QQ 机器人 AppSecret（输入不回显）：" app_secret
    printf '\n'
fi

[[ "$app_id" =~ ^[0-9]+$ ]] || \
    fail "QQ_APP_ID 为空或不是数字。请编辑 .env 后重新运行。"
[[ -n "$app_secret" ]] || \
    fail "QQ_APP_SECRET 为空。请编辑 .env 后重新运行。"

set_env QQ_APP_ID "$app_id"
set_env QQ_APP_SECRET "$app_secret"

puid="$(get_env PUID)"
pgid="$(get_env PGID)"
puid="${puid:-$(id -u)}"
pgid="${pgid:-$(id -g)}"
[[ "$puid" =~ ^[0-9]+$ && "$pgid" =~ ^[0-9]+$ ]] || \
    fail "PUID 和 PGID 必须是数字。"
set_env PUID "$puid"
set_env PGID "$pgid"

mkdir -p app/data app/logs backups
if [[ "$(id -u)" == "$puid" && "$(id -g)" == "$pgid" ]]; then
    :
elif ((EUID == 0)); then
    chown -R "$puid:$pgid" app/data app/logs backups
elif command -v sudo >/dev/null 2>&1; then
    sudo chown -R "$puid:$pgid" app/data app/logs backups
else
    fail "请将 app/data、app/logs、backups 的所有者改为 $puid:$pgid。"
fi

if ((USE_FASTGPT)); then
    [[ -f compose.fastgpt.yaml ]] || fail "缺少 compose.fastgpt.yaml。"
    docker network inspect fastgpt_app >/dev/null 2>&1 || \
        fail "未找到外部 Docker 网络 fastgpt_app。"
fi

log "配置与持久化目录已准备完成；真实凭据仅保存在本机 .env。"
if ((PREPARE_ONLY)); then
    log "仅初始化模式完成，未构建或启动容器。"
    exit 0
fi

compose_files=(-f compose.yaml)
if ((USE_FASTGPT)); then
    compose_files+=(-f compose.fastgpt.yaml)
fi

log "开始构建并启动 NRNSBotPro。"
docker compose "${compose_files[@]}" up -d --build
docker compose "${compose_files[@]}" ps
log "部署完成。查看日志：docker compose ${compose_files[*]} logs -f bot"
