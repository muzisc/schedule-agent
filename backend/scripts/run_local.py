"""用一个终端启动本机课设环境。退出时只关闭本次启动的服务。"""

import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

BACKEND = Path(__file__).resolve().parents[1]
FRONTEND = BACKEND.parent / "frontend"
HOME = "http://127.0.0.1:5173/"
HTTP = build_opener(ProxyHandler({}))


def wait_ready(process, url):
    for _ in range(120):
        if process.poll() is not None:
            raise RuntimeError(f"服务启动失败，请检查上方日志和端口占用情况。{url}")
        try:
            with HTTP.open(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(0.25)
    raise RuntimeError(f"等待服务超时，未能访问 {url}")


def main():
    for port in (8000, 5173):
        with socket.socket() as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(f"端口 {port} 已被占用，请先检查是否已启动智航日程。")
    node = shutil.which("node.exe")
    vite = FRONTEND / "node_modules/vite/bin/vite.js"
    if not node or not vite.is_file():
        raise RuntimeError("请检查 Node.js，并在 frontend 目录运行 npm ci。")
    if not (BACKEND / ".env").is_file():
        raise RuntimeError("请从项目上一级目录运行“启动智航日程.cmd”，按提示准备环境。")

    # 健康接口只检查服务可用性，避免缺少本地库时把空库误判为可登录。
    if not (BACKEND / "dev.db").is_file():
        sys.path.insert(0, str(BACKEND))
        from app.core.config import settings

        if settings.database_url == "sqlite:///./dev.db":
            raise RuntimeError("缺少 backend/dev.db。已有数据请从备份恢复，新环境请运行“首次安装.cmd”。")

    services = []
    try:
        print("正在启动智航日程，请保持此窗口打开。", flush=True)
        api = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", "8000"], cwd=BACKEND,
        )
        services.append(api)
        wait_ready(api, "http://127.0.0.1:8000/api/health")
        ui = subprocess.Popen(
            [node, str(vite), "--host", "127.0.0.1", "--port", "5173", "--strictPort"],
            cwd=FRONTEND,
        )
        services.append(ui)
        wait_ready(ui, HOME)
        wait_ready(ui, HOME + "api/health")
        print(f"访问 {HOME} ，在此窗口按回车即可停止。", flush=True)
        if "--no-browser" not in sys.argv:
            webbrowser.open(HOME)
        input()
    finally:
        for proc in reversed(services):
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        pass
    except (OSError, RuntimeError) as exc:
        sys.exit(str(exc))
