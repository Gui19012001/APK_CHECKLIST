import hashlib
import hmac
import json
import socket
import time
import secrets
import re

PORT = 8766
API_PORT = 8765
SERVICE = "IBERO_QUALIDADE_V1"

def assinatura(key, tipo, nonce):
    return hmac.new(key.encode("utf-8"), f"{SERVICE}|{tipo}|{nonce}|{API_PORT}".encode(), hashlib.sha256).hexdigest()

def pacote(key, tipo, nonce):
    return json.dumps({"service": SERVICE, "type": tipo, "nonce": nonce, "mac": assinatura(key, tipo, nonce)}).encode()

def validar(raw, key, tipo, nonce=None):
    try:
        d = json.loads(raw)
        n = d["nonce"]
        if not isinstance(n, str) or not re.fullmatch(r"[0-9a-f]{32}", n): return None
        if nonce is not None and n != nonce: return None
        if d["service"] != SERVICE or d["type"] != tipo: return None
        if not hmac.compare_digest(d["mac"], assinatura(key, tipo, n)): return None
        return n
    except (ValueError, TypeError, KeyError, AttributeError):
        return None

def descobrir(key, timeout=3.0, destinos=None):
    if not key: raise ValueError("Chave de integração não configurada.")
    nonce = secrets.token_hex(16)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", 0))
        for destino in destinos or ["255.255.255.255"]:
            try: sock.sendto(pacote(key, "request", nonce), (destino, PORT))
            except OSError: pass
        fim = time.monotonic() + timeout
        while time.monotonic() < fim:
            sock.settimeout(max(0.01, fim - time.monotonic()))
            try: raw, addr = sock.recvfrom(2048)
            except socket.timeout: break
            if addr[1] == PORT and validar(raw, key, "response", nonce):
                return f"http://{addr[0]}:{API_PORT}"
    return None
