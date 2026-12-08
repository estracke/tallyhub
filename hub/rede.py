"""Conversa com os tallys por UDP. Só a biblioteca padrão do Python.

O tally se apresenta (por broadcast, até achar o hub) e o hub responde direto para ele:
  tally -> hub:7411   {"v":1,"id":"aabbccddeeff","cam":1,"name":"Grua","rssi":-52}   1 vez por segundo
  hub -> tally:7412   {"v":1,"seq":42,"air":false,"src":"OBS","t":{"1":"pgm"}}        quando muda e a cada 0,5 s
Sem sinal da mesa, o hub manda a mensagem sem o "t": o tally sabe que o hub existe, mas não acende cor.
"""
import asyncio
import ctypes
import json
import socket
import sys
import time

HUB_PORT = 7411
TALLY_TIMEOUT = 5.0
MAX_TALLIES = 64  # lixo na rede não enche a memória


def log(text):
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


def open_socket(host, port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((host, port))
    except OSError:
        sock.close()
        raise
    sock.setblocking(False)
    if sys.platform == "win32":
        # No Windows, um tally que some faz a próxima leitura falhar e o asyncio para de ler. Desliga isso.
        ioctl = ctypes.WinDLL("ws2_32").WSAIoctl
        ioctl.argtypes = [ctypes.c_size_t, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
                          ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        flag, returned = ctypes.c_int(0), ctypes.c_ulong(0)
        SIO_UDP_CONNRESET = 0x9800000C
        ioctl(sock.fileno(), SIO_UDP_CONNRESET, ctypes.byref(flag), ctypes.sizeof(flag), None, 0,
              ctypes.byref(returned), None, None)
    return sock


def parse_hello(data):
    """Devolve os dados do tally, ou None se o pacote não for de um tally."""
    try:
        hello = json.loads(data)
        if hello["v"] != 1:
            return None
        tally = {"id": hello["id"], "cam": int(hello["cam"]), "name": str(hello.get("name") or "")[:32],
                 "rssi": int(hello.get("rssi") or 0)}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(tally["id"], str) or not 1 <= len(tally["id"]) <= 32 or not 1 <= tally["cam"] <= 9999:
        return None
    return tally


class Tallies(asyncio.DatagramProtocol):
    def __init__(self, message):
        self.message = message  # função que monta o pacote com o estado atual
        self.online = {}        # id -> dados do tally
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, address):
        tally = parse_hello(data)
        if tally is None:
            return
        known = self.online.get(tally["id"])
        if known is None and len(self.online) >= MAX_TALLIES:
            return
        self.online[tally["id"]] = dict(tally, address=address, seen=time.monotonic())
        if known is None or known["address"] != address:
            log(f"tally conectou: {tally['name'] or tally['id']}, câmera {tally['cam']} ({address[0]})")
            self.transport.sendto(self.message(), address)

    def error_received(self, error):
        log(f"rede: {error}")

    def expire(self):
        limit = time.monotonic() - TALLY_TIMEOUT
        for key in [k for k, t in self.online.items() if t["seen"] < limit]:
            log(f"tally saiu: {self.online.pop(key)['name'] or key}")

    def publish(self):
        self.expire()
        if self.transport and self.online:
            data = self.message()
            for tally in self.online.values():
                self.transport.sendto(data, tally["address"])

    def listing(self):
        found = [{"id": t["id"], "ip": t["address"][0], "cam": t["cam"], "name": t["name"], "rssi": t["rssi"]}
                 for t in self.online.values()]
        return sorted(found, key=lambda t: (t["cam"], t["id"]))
