import json
import struct
from typing import Dict, Any

def send_msg(sock, data: Dict[str, Any]) -> None:
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    sock.sendall(struct.pack("!I", len(raw)) + raw)

def recv_msg(sock) -> Dict[str, Any]:
    header = recvall(sock, 4)
    if not header:
        raise ConnectionError("Client disconnected")
    (length,) = struct.unpack("!I", header)
    raw = recvall(sock, length)
    return json.loads(raw.decode("utf-8"))

def recvall(sock, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return b""
        buf += chunk
    return buf
