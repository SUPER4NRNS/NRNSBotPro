import asyncio
import ipaddress
import logging
import platform
import shutil
import socket
import subprocess

import aiohttp


REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=15)
BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; NRNSBot/2.0)",
}


async def _request_json(url, *, params=None, headers=None):
    request_headers = dict(BROWSER_HEADERS)
    request_headers.update(headers or {})
    async with aiohttp.ClientSession(timeout=REQUEST_TIMEOUT) as session:
        async with session.get(url, params=params, headers=request_headers) as response:
            if response.status != 200:
                raise RuntimeError(f"查询服务返回 HTTP {response.status}")
            return await response.json(content_type=None)


def _ipwho_text(data):
    connection = data.get("connection") or {}
    timezone = data.get("timezone") or {}
    rows = [
        f"IP：{data.get('ip', '未知')}",
        f"位置：{data.get('country') or '未知'} {data.get('region') or ''} {data.get('city') or ''}".rstrip(),
        f"经纬度：{data.get('latitude', '未知')}, {data.get('longitude', '未知')}",
        f"时区：{timezone.get('id') or '未知'}",
        f"运营商：{connection.get('isp') or connection.get('org') or '未知'}",
        f"ASN：{connection.get('asn') or '未知'}",
    ]
    return "\n".join(rows)


def _ipapi_text(data):
    rows = [
        f"IP：{data.get('ip', '未知')}",
        f"位置：{data.get('country_name') or '未知'} {data.get('region') or ''} {data.get('city') or ''}".rstrip(),
        f"经纬度：{data.get('latitude', '未知')}, {data.get('longitude', '未知')}",
        f"时区：{data.get('timezone') or '未知'}",
        f"运营商：{data.get('org') or '未知'}",
        f"ASN：{data.get('asn') or '未知'}",
    ]
    return "\n".join(rows)


async def _resolve_ip(address):
    value = str(address).strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        pass
    try:
        loop = asyncio.get_running_loop()
        records = await loop.getaddrinfo(value, None, type=socket.SOCK_STREAM)
        for family, _, _, _, sockaddr in records:
            if family in {socket.AF_INET, socket.AF_INET6}:
                return str(ipaddress.ip_address(sockaddr[0]))
    except (OSError, ValueError):
        pass
    raise ValueError("请输入有效的 IP 地址或可解析的域名")


async def fetch_ip_info(ip):
    """查询 IP 归属地；主接口不可用时自动切换备用接口。"""
    try:
        resolved = await _resolve_ip(ip)
    except ValueError as exc:
        return {"error": str(exc)}

    try:
        data = await _request_json(f"https://ipwho.is/{resolved}")
        if data.get("success"):
            return {"result": {"disp": _ipwho_text(data)}}
        logging.info("ipwho.is 查询未成功: %s", data.get("message") or data)
    except Exception as exc:
        logging.info("ipwho.is 查询失败，尝试备用接口: %s", exc)

    try:
        data = await _request_json(f"https://ipapi.co/{resolved}/json/")
        if data.get("error"):
            return {"error": str(data.get("reason") or "IP 地址查询失败")}
        return {"result": {"disp": _ipapi_text(data)}}
    except Exception as exc:
        logging.warning("备用 IP 查询接口失败: %s", exc)
        return {"error": "IP 查询服务暂时不可用，请稍后重试"}


_DELIVERY_PREFIXES = {
    "SF": "shunfeng",
    "JD": "jd",
    "YT": "yuantong",
    "ZTO": "zhongtong",
    "YD": "yunda",
    "STO": "shentong",
    "JT": "jtexpress",
    "EMS": "ems",
}
_DELIVERY_CANDIDATES = [
    "shunfeng", "jd", "shentong", "yuantong", "yunda",
    "zhongtong", "jtexpress", "ems",
]
_DELIVERY_STATES = {
    "0": "运输中",
    "1": "已揽收",
    "2": "疑难件",
    "3": "已签收",
    "4": "退签",
    "5": "派送中",
    "6": "退回",
}


def _delivery_carriers(number):
    upper = number.upper()
    for prefix in sorted(_DELIVERY_PREFIXES, key=len, reverse=True):
        if upper.startswith(prefix):
            return [_DELIVERY_PREFIXES[prefix]]
    return _DELIVERY_CANDIDATES


async def fetch_delivery_info(nu, carrier=None):
    """通过快递100网页查询轨迹，支持常见前缀识别和手动指定公司代码。"""
    number = str(nu).strip()
    if not number or not number.replace("-", "").isalnum():
        return {"error": "快递单号格式不正确"}
    carriers = [carrier] if carrier else _delivery_carriers(number)
    last_message = "未查询到物流轨迹"
    headers = {"Referer": "https://www.kuaidi100.com/"}
    for company in carriers:
        try:
            data = await _request_json(
                "https://www.kuaidi100.com/query",
                params={"type": company, "postid": number},
                headers=headers,
            )
        except Exception as exc:
            last_message = "快递查询服务暂时不可用"
            logging.info("快递查询失败 carrier=%s: %s", company, exc)
            continue
        tracks = [
            item for item in data.get("data") or []
            if str(item.get("context") or "").strip() not in {"", "查无结果"}
        ]
        if str(data.get("status")) == "200" and tracks:
            return {
                "result": {
                    "status": _DELIVERY_STATES.get(str(data.get("state")), "状态未知"),
                    "info": tracks,
                    "carrier": company,
                }
            }
        if any(str(item.get("context") or "").strip() == "查无结果" for item in data.get("data") or []):
            last_message = "查无结果"
        else:
            last_message = str(data.get("message") or last_message)
    return {"error": f"{last_message}\n可用“查快递 公司代码 单号”指定公司，例如：查快递 shunfeng SF1234567890123"}


async def ping_test(address_or_ip):
    if not shutil.which("ping"):
        return {"error": "服务器未安装 ping 工具，请使用最新镜像重新构建容器。"}
    if platform.system().lower() == "windows":
        command = ["ping", "-n", "4", address_or_ip]
    else:
        command = ["ping", "-c", "4", address_or_ip]
    proc = await asyncio.create_subprocess_exec(
        *command, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=15)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return {"error": "ping 执行超时"}

    def decode_output(value):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.decode("gb18030", errors="ignore")

    stdout_decoded = decode_output(stdout)
    stderr_decoded = decode_output(stderr)
    if proc.returncode == 0:
        return {"result": stdout_decoded}
    detail = stderr_decoded.strip() or stdout_decoded.strip() or "目标不可达"
    return {"error": detail}
