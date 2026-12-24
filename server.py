import os
import socket

import uvicorn


def get_lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8765"))
    lan_ip = get_lan_ip()
    print(f"Imposter Game backend running:")
    print(f"  Local:   http://127.0.0.1:{port}/")
    print(f"  Mobile:  http://{lan_ip}:{port}/  (same Wi-Fi)")
    print(f"  Health:  http://127.0.0.1:{port}/health")
    uvicorn.run("app:app", host=host, port=port, log_level="info")
