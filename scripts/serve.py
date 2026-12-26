"""Start the built course app; optionally make a QR code for classmates."""

import argparse
import http.client
import json
import time
from pathlib import Path
import socket
import sys
from urllib.parse import urlsplit

import uvicorn


ROOT = Path(__file__).resolve().parents[1]


def classroom_url(port: int) -> str:
    # Ask the OS for its routed source address. No datagram is sent.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            ip = probe.getsockname()[0]
            if not ip.startswith("127."):
                return f"http://{ip}:{port}"
    except OSError:
        pass
    for address in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
        ip = address[4][0]
        if not ip.startswith(("127.", "169.254.")):
            return f"http://{ip}:{port}"
    raise SystemExit("找不到局域网 IPv4 地址。请连入同一网络并使用 --public-url 指定访问地址。")


def running_instance(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=0.45)
    try:
        connection.request("GET", "/setup/instance")
        response = connection.getresponse()
        if response.status == 200 and response.getheader("Content-Type", "").startswith("application/json"):
            info = json.loads(response.read(1024))
            if isinstance(info, dict) and info.get("app") == "edible-botany-atlas" and info.get("version") == 2:
                return info
    except (OSError, http.client.HTTPException, ValueError):
        pass
    finally:
        connection.close()
    return None


def show(port, setup, open_page, classroom, mobile_preview=False):
    base = f"http://127.0.0.1:{port}"
    print(f"食植图鉴  {base}/\n本机管理{'与手机扫码' if classroom else ''}  {base}/setup", flush=True)
    if mobile_preview:
        print(f"手机版预览  {base}/mobile-preview.html", flush=True)
    if open_page:
        import webbrowser
        path = "/setup" if setup else "/mobile-preview.html" if mobile_preview else "/"
        webbrowser.open(base + path)


def main():
    parser = argparse.ArgumentParser(description="启动食植图鉴")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--classroom", action="store_true", help="允许同学扫码访问")
    parser.add_argument("--public-url", help="二维码使用的外部访问地址")
    destination = parser.add_mutually_exclusive_group()
    destination.add_argument("--setup", action="store_true", help="打开本机管理页")
    destination.add_argument("--mobile-preview", action="store_true", help="在电脑上预览手机版")
    parser.add_argument("--open", action="store_true", help="在浏览器中打开")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口必须在 1 到 65535 之间")
    if args.public_url and not args.classroom:
        parser.error("--public-url 与 --classroom 一起使用")
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise SystemExit("请先在 frontend 目录运行 npm ci 和 npm run build。")

    phone_url = None
    if args.classroom:
        try:
            phone_url = (args.public_url or classroom_url(args.port)).rstrip("/")
        except (OSError, SystemExit):
            print("未找到局域网地址，本次仅开放本机访问。")
        if phone_url:
            target = urlsplit(phone_url)
            if (target.scheme not in ("http", "https") or not target.hostname or target.username
                    or target.path or target.fragment or target.query):
                parser.error("--public-url 需要完整的 http 或 https 站点地址")

    host = "0.0.0.0" if phone_url else "127.0.0.1"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind((host, args.port))
        except OSError as exc:
            # A second double-click can arrive while the first instance is still starting.
            for attempt in range(12):
                info = running_instance(args.port)
                if info:
                    print("图鉴已在运行，正在使用原来的服务。", flush=True)
                    show(args.port, args.setup, args.open, info["classroom"], args.mobile_preview)
                    return
                time.sleep(0.18)
            raise SystemExit(f"端口 {args.port} 已被其他程序或旧版占用，无法启动。"
                             "请先关闭占用该端口的程序，再重新打开图鉴。") from exc

        sys.path.insert(0, str(ROOT))
        from backend.main import create_app

        app = create_app(setup_port=args.port, phone_url=phone_url)

        class AtlasServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    app.state.export_qr()
                    show(args.port, args.setup, args.open, bool(phone_url), args.mobile_preview)

        config = uvicorn.Config(app, host=host, port=args.port, proxy_headers=False, access_log=False)
        AtlasServer(config).run(sockets=[listener])


if __name__ == "__main__":
    main()
