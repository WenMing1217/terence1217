"""Desktop launcher for the TPD/QMS Flask web app.

Double-clicking the packaged EXE will start the local Flask server and
open the browser automatically at http://127.0.0.1:5000.
"""

import os
import socket
import threading
import time
import webbrowser

from tpd_app import create_app


def _find_free_port(start_port: int = 5000, max_tries: int = 50) -> int:
    """Return an available localhost port, preferring 5000."""
    for port in range(start_port, start_port + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("No free local port found for the web server.")


def _open_browser_later(url: str, delay_seconds: float = 1.2) -> None:
    def _open() -> None:
        time.sleep(delay_seconds)
        webbrowser.open(url)

    threading.Thread(target=_open, daemon=True).start()


if __name__ == "__main__":
    # Avoid matplotlib trying to use a GUI backend inside a frozen app.
    os.environ.setdefault("MPLBACKEND", "Agg")

    app = create_app()
    port = _find_free_port(5000)
    url = f"http://127.0.0.1:{port}"
    _open_browser_later(url)

    print("TPD/QMS 数据分析系统正在运行")
    print(f"浏览器地址: {url}")
    print("关闭此窗口即可退出程序。")

    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
