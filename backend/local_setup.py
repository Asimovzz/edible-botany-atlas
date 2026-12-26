"""Loopback-only administration and same-port classroom access."""

import asyncio
import io
import os
import secrets
from pathlib import Path
from string import Template
from urllib.parse import parse_qs, urlsplit

import qrcode
from fastapi import Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from .recognition import QwenError, QwenRecognition


PAGE = Template(Path(__file__).with_name("setup.html").read_text(encoding="utf-8"))
PAIR_COOKIE = "botany_classroom"
HEADERS = {
    "Cache-Control": "private, no-store",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": ("default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; "
                                "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"),
}


def install_setup(app, port, phone_url):
    local_host = f"127.0.0.1:{port}"
    phone_host = urlsplit(phone_url).netloc if phone_url else None
    paired = secrets.token_urlsafe(24)
    lock = asyncio.Lock()

    def make_qr():
        png = io.BytesIO()
        qrcode.make(f"{phone_url}/join/{paired}").save(png, format="PNG")
        return png.getvalue()

    def export_qr():
        if phone_url:
            path = app.state.credentials.path.parent / "classroom-qr.png"
            try:
                path.write_bytes(make_qr())
            except OSError:
                print("二维码文件未能写入，请使用本机管理页扫码。", flush=True)

    app.state.export_qr = export_qr

    @app.middleware("http")
    async def gate(request, call_next):
        # Do not trust proxy headers for administrator access.
        peer = request.client and request.client.host == "127.0.0.1"
        host = request.headers.get("host", "")
        local = peer and host == local_host
        path = request.scope["path"]
        if path.startswith("/setup"):
            if not local:
                return Response(status_code=404)
            if request.method == "POST" and request.headers.get("origin") != f"http://{local_host}":
                return Response(status_code=403)
        elif not (local or (peer and host == f"localhost:{port}")):
            if not phone_host or host != phone_host:
                return PlainTextResponse("请用手机扫描电脑上的图鉴二维码。", status_code=403)
            if path == f"/join/{paired}" and request.method == "GET":
                response = RedirectResponse("/#/capture", status_code=303,
                                            headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
                response.set_cookie(PAIR_COOKIE, paired, httponly=True, samesite="lax",
                                    secure=phone_url.startswith("https://"))
                return response
            if request.cookies.get(PAIR_COOKIE) != paired:
                return PlainTextResponse("请重新扫描电脑上的图鉴二维码。", status_code=403)
        return await call_next(request)

    def page(message="", status=200):
        store = app.state.credentials
        ready = bool(app.state.recognizer.key)
        managed = bool(store.environment_key)
        writable = os.name == "nt" and not managed
        if not message and store.read_error:
            message = "此账户无法读取上次保存的密钥，请重新设置。"
        if managed:
            source = "正在使用服务器环境变量。更改后请重启图鉴。"
        elif ready:
            source = "已在此电脑加密保存。用同一 Windows 账户重启图鉴即可继续使用。"
        elif writable:
            source = "在这里配置一次，使用图鉴的同学就能直接识别。"
        else:
            source = "请在服务器设置 DASHSCOPE_API_KEY 后重启图鉴。"
        body = PAGE.substitute(
            message=message, state="识图已启用" if ready else "设置拍照识图", source=source,
            form_hidden="" if writable and not ready else "hidden",
            ready_hidden="" if ready and not managed else "hidden",
            phone_hidden="" if phone_url else "hidden",
            qr_src='src="/setup/qr"' if phone_url else "",
        )
        return HTMLResponse(body, status_code=status, headers=HEADERS)

    @app.get("/setup", include_in_schema=False)
    async def show():
        return page()

    @app.get("/setup/instance", include_in_schema=False)
    async def instance():
        return {"app": "edible-botany-atlas", "version": 2, "classroom": bool(phone_url),
                "configured": bool(app.state.recognizer.key)}

    @app.get("/setup/qr", include_in_schema=False)
    async def qr():
        if not phone_url:
            return Response(status_code=404)
        return Response(make_qr(), media_type="image/png", headers=HEADERS)

    @app.post("/setup", include_in_schema=False)
    async def configure(request: Request):
        nonlocal paired
        length = request.headers.get("content-length", "")
        if (request.headers.get("content-type") != "application/x-www-form-urlencoded"
                or not length.isdecimal() or not 0 < int(length) <= 4096):
            return page("请在本机管理页填写密钥。", 400)
        try:
            fields = parse_qs((await request.body()).decode("ascii"), max_num_fields=1)
            key = fields["key"][0].strip()
            if not (0 < len(key) <= 256 and key.isascii() and key.isprintable() and " " not in key):
                raise ValueError
        except (ValueError, KeyError):
            return page("请检查密钥是否完整，并删除多余空格。", 400)
        async with lock:
            if app.state.recognizer.key:
                return RedirectResponse("/setup", status_code=303, headers=HEADERS)
            if os.name != "nt":
                return page("请使用服务器环境变量。", 400)
            candidate = QwenRecognition(app.state.recognizer.client, api_key=key)
            try:
                await candidate.verify()
            except QwenError as exc:
                return page(str(exc), exc.status)
            try:
                app.state.credentials.save(key)
            except OSError:
                return page("无法加密保存密钥，请检查本机账户和数据目录。", 500)
            app.state.recognizer = candidate
            paired = secrets.token_urlsafe(24)
            export_qr()
        return RedirectResponse("/setup", status_code=303, headers=HEADERS)

    @app.post("/setup/clear", include_in_schema=False)
    async def clear():
        nonlocal paired
        async with lock:
            if app.state.credentials.environment_key:
                return page("识图由服务器环境变量管理。", 409)
            try:
                app.state.credentials.forget()
            except OSError:
                return page("无法清除本机密钥，请检查目录权限。", 500)
            app.state.recognizer = QwenRecognition(app.state.recognizer.client, api_key="")
            paired = secrets.token_urlsafe(24)
            export_qr()
        return RedirectResponse("/setup", status_code=303, headers=HEADERS)
