"""Conversa com os tallys por UDP. Só a biblioteca padrão do Python.

O tally se apresenta (por broadcast, até achar o hub) e o hub responde direto para ele:
  tally -> hub:7411   {"v":1,"id":"aabbccddeeff","cam":1,"name":"Grua","rssi":-52,   1 vez por segundo
                       "board":"d1_mini","fw":"1.2.0","free":671744}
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


class _SockAddr(ctypes.Structure):
    _fields_ = [("family", ctypes.c_ushort), ("port", ctypes.c_ushort), ("ip", ctypes.c_ubyte * 4)]


class _Unicast(ctypes.Structure):  # começo de IP_ADAPTER_UNICAST_ADDRESS
    pass


_Unicast._fields_ = [("head", ctypes.c_ulonglong), ("next", ctypes.POINTER(_Unicast)),
                     ("address", ctypes.POINTER(_SockAddr))]


class _Adapter(ctypes.Structure):  # começo de IP_ADAPTER_ADDRESSES
    pass


_Adapter._fields_ = [("head", ctypes.c_ulonglong), ("next", ctypes.POINTER(_Adapter)), ("id", ctypes.c_char_p),
                     ("unicast", ctypes.POINTER(_Unicast)), ("anycast", ctypes.c_void_p),
                     ("multicast", ctypes.c_void_p), ("dns", ctypes.c_void_p), ("suffix", ctypes.c_wchar_p),
                     ("description", ctypes.c_wchar_p), ("name", ctypes.c_wchar_p)]


def _windows_adapters():
    """[(ip, nome da placa)] como o Windows mostra: "Ethernet", "Wi-Fi", "Tailscale"..."""
    function = ctypes.WinDLL("iphlpapi").GetAdaptersAddresses
    size = ctypes.c_ulong(32 * 1024)
    for _ in range(3):
        buffer = ctypes.create_string_buffer(size.value)
        result = function(socket.AF_INET, 0, None, buffer, ctypes.byref(size))
        if result != 111:  # ERROR_BUFFER_OVERFLOW: 'size' já veio com o tamanho certo
            break
    if result:
        raise OSError(f"GetAdaptersAddresses: erro {result}")
    found = []
    adapter = ctypes.cast(buffer, ctypes.POINTER(_Adapter))
    while adapter:
        unicast = adapter.contents.unicast
        while unicast:
            ip = ".".join(str(part) for part in unicast.contents.address.contents.ip)
            found.append((ip, adapter.contents.name))
            unicast = unicast.contents.next
        adapter = adapter.contents.next
    return found


def adapters():
    """IPs deste PC com o nome da placa. O da rede principal (a do roteador) vem primeiro."""
    try:
        found = _windows_adapters() if sys.platform == "win32" else []
        if not found:
            found = [(i[4][0], "") for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        found = []
    # fora: o próprio PC (127) e placas sem rede (169.254)
    names = {ip: name for ip, name in found if not ip.startswith(("127.", "169.254.", "0."))}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # UDP: só escolhe a rota, não envia nada
            main = probe.getsockname()[0]
    except OSError:
        main = None
    return [{"ip": ip, "name": names[ip]} for ip in sorted(names, key=lambda ip: (ip != main, ip))]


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
                 "rssi": int(hello.get("rssi") or 0),
                 # placa, versão e espaço para atualizar; tallys com programa antigo não mandam
                 "board": str(hello.get("board") or "")[:32], "fw": str(hello.get("fw") or "")[:16],
                 "free": int(hello.get("free") or 0)}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(tally["id"], str) or not 1 <= len(tally["id"]) <= 32 or not 1 <= tally["cam"] <= 9999:
        return None
    return tally


class Tallies(asyncio.DatagramProtocol):
    def __init__(self, message):
        self.message = message  # função que monta o pacote com o estado atual
        self.adjust = None      # (tally, pacote) -> pacote, quando um tally precisa receber algo diferente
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
                self.transport.sendto(self.adjust(tally, data) if self.adjust else data, tally["address"])

    def listing(self):
        keys = ("id", "cam", "name", "rssi", "board", "fw", "free")
        found = [dict({key: t[key] for key in keys}, ip=t["address"][0]) for t in self.online.values()]
        return sorted(found, key=lambda t: (t["cam"], t["id"]))
