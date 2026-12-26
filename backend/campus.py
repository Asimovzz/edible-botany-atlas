"""Deployment-only restrictions for the single-process campus instance."""

import asyncio
from collections import deque
from ipaddress import IPv4Address, IPv4Network
from time import monotonic

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware


def network_denied(request: Request, address: IPv4Address | None):
    headers = {"Cache-Control": "no-store"}
    if request.method in {"GET", "HEAD"} and request.url.path in {"/", "/index.html", "/mobile-preview.html"}:
        # Show only the network prefix so a visitor can report a routing mismatch.
        prefix = f"{address.packed[0]}.{address.packed[1]}.*.*" if address else "未知"
        return HTMLResponse(f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>食植图鉴 · 校园访问</title>
<style>
body {{margin:0 auto;padding:12vh 24px;max-width:26rem;background:#f8f8f1;
       color:#203f32;font:17px/1.65 system-ui,sans-serif}}
h1 {{font-size:1.4rem;line-height:1.4}}
a {{display:inline-block;padding:.55rem 1.4rem;background:#235842;color:white;
   text-decoration:none;border-radius:2rem}}
</style></head><body><main>
<strong>食植图鉴</strong>
<h1>当前网络暂时无法访问图鉴</h1>
<p>请连接校园 Wi-Fi（PKU Secure），再重新打开图鉴。</p>
<p>如果已经连接，请将此页截图发给作品负责人。服务器看到的网段为 {prefix}。</p>
<a href="/">重新打开图鉴</a>
</main></body></html>""", status_code=403, headers=headers)
    return JSONResponse({"detail": "仅限指定校园网段访问。"}, status_code=403,
                        media_type="application/json; charset=utf-8", headers=headers)


def install_campus(app, network: str, hostname: str):
    allowed = tuple(IPv4Network(item.strip()) for item in network.split(","))
    host = IPv4Address(hostname)
    if not all(net.is_private for net in allowed) or not any(host in net for net in allowed):
        raise ValueError("Campus networks must be private and include the server address")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[hostname], www_redirect=False)
    uploads = deque()
    processing = asyncio.Semaphore(2)

    @app.middleware("http")
    async def campus_access(request: Request, call_next):
        # Run Uvicorn with --no-proxy-headers so this is always the TCP peer.
        try:
            address = IPv4Address(request.client.host) if request.client else None
        except ValueError:
            address = None
        if address is None or not any(address in net for net in allowed):
            return network_denied(request, address)
        path = request.url.path.rstrip("/")
        if path in {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect", "/setup"} or path.startswith("/setup/"):
            return JSONResponse({"detail": "未找到页面。"}, status_code=404)
        if request.method == "POST" and path == "/api/identify":
            if not request.headers.get("content-length", "").isdigit():
                return JSONResponse({"detail": "请选择本地照片并重试。"}, status_code=411)
            now = monotonic()
            while uploads and now - uploads[0][0] >= 60:
                uploads.popleft()
            peer = request.client.host
            if len(uploads) >= 40 or sum(ip == peer for _, ip in uploads) >= 8:
                return JSONResponse({"detail": "上传较频繁，请稍后再试。"}, status_code=429,
                                    headers={"Retry-After": "60"})
            uploads.append((now, peer))
            async with processing:
                return await call_next(request)
        return await call_next(request)
