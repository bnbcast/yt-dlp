"""Android entry point called from MainActivity.java (Chaquopy)."""

import threading

from webui import server as web_server

_server = None
_thread = None
_lock = threading.Lock()


def start_server(home_dir):
    """Start the local web UI in a background thread and return its port."""
    global _server, _thread
    with _lock:
        if _server is not None:
            return _server.server_port
        _server = web_server.create_server(
            output_dir=home_dir,
            host='127.0.0.1',
            port=0,
            platform_kind='android',
        )
        _thread = threading.Thread(
            target=_server.serve_forever,
            name='webui-server',
            daemon=True,
        )
        _thread.start()
        return _server.server_port


def stop_server():
    global _server, _thread
    with _lock:
        if _server is None:
            return
        _server.shutdown()
        _server.server_close()
        _server = None
        _thread = None
