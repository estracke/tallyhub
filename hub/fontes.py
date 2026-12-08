"""Fontes de tally do hub: Simulador, ATEM, vMix e OBS.

Cada fonte mantém UMA conexão e expõe o mesmo estado:
  ready  há dados atuais? Se não, o hub para de publicar e os tallys piscam amarelo.
  pgm    conjunto de entradas no programa (números; no OBS, nomes de cena)
  pvw    conjunto de entradas no preview
  air    transmitindo
"""
import asyncio
import base64
import hashlib
import json
import os
import struct
import time

from rede import log


class Source:
    label = "?"
    retry_seconds = 3.0

    def __init__(self, settings, on_change):
        self.settings = settings
        self.on_change = on_change
        self.pgm, self.pvw, self.air = set(), set(), False
        self.connected = False
        self.detail = "iniciando"
        self.reconnects = 0
        self.scenes = []

    @property
    def ready(self):
        return self.connected

    def update(self, pgm=None, pvw=None, air=None):
        before = (self.pgm, self.pvw, self.air)
        self.pgm = self.pgm if pgm is None else set(pgm)
        self.pvw = self.pvw if pvw is None else set(pvw)
        self.air = self.air if air is None else bool(air)
        if before != (self.pgm, self.pvw, self.air):
            self.on_change()

    def drop(self):
        """Esquece o estado: nunca repassar cor antiga depois de perder a conexão."""
        self.connected = False
        self.pgm, self.pvw, self.air = set(), set(), False

    async def run(self):
        while True:
            try:
                await self.session()
                self.detail = "conexão encerrada"
            except asyncio.CancelledError:
                self.drop()
                raise
            except ConnectionRefusedError:
                self.detail = "conexão recusada: o programa está aberto e com o controle por rede ligado?"
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError) as error:
                self.detail = str(error) or "sem resposta: confira o IP"
            except (ValueError, KeyError, TypeError) as error:
                self.detail = f"resposta inesperada: {error}"
            self.drop()
            self.reconnects += 1
            log(f"{self.label}: {self.detail}; nova tentativa em {self.retry_seconds:.0f} s")
            await asyncio.sleep(self.retry_seconds)

    async def session(self):
        raise NotImplementedError


# ---------------------------------------------------------------- Simulador

class SimSource(Source):
    """Mesa de corte de mentira, controlada pela página do hub."""

    label = "Simulador"

    def __init__(self, settings, on_change):
        super().__init__(settings, on_change)
        self.cameras = int(settings.get("cameras", 8))
        self.muted = False
        self.connected = True
        self.pgm, self.pvw = {1}, {2}
        self.detail = "controle pelos botões da página"

    @property
    def ready(self):
        return not self.muted

    def command(self, action, camera=None):
        if action == "pgm" and 1 <= camera <= self.cameras:
            self.update(pgm=[camera])
        elif action == "pvw" and 1 <= camera <= self.cameras:
            self.update(pvw=[camera])
        elif action == "cut":
            self.update(pgm=self.pvw, pvw=self.pgm)
        elif action == "air":
            self.update(air=not self.air)
        elif action == "mute":
            self.muted = not self.muted
            self.detail = "parado de propósito (teste)" if self.muted else "controle pelos botões da página"
            self.on_change()

    async def run(self):
        await asyncio.Event().wait()


# ---------------------------------------------------------------- vMix

def parse_vmix_tally(line):
    """'TALLY OK 0120' -> (programa, preview). Posição = número da entrada; 1 = programa, 2 = preview."""
    states = line.split()[2] if len(line.split()) > 2 else ""
    return ({i for i, c in enumerate(states, 1) if c == "1"},
            {i for i, c in enumerate(states, 1) if c == "2"})


class VmixSource(Source):
    """API TCP do vMix (porta 8099)."""

    label = "vMix"

    async def session(self):
        host, port = self.settings.get("ip") or "127.0.0.1", int(self.settings.get("port") or 8099)
        self.detail = f"conectando em {host}:{port}"
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)

        async def poll():
            # Sem mudança o vMix fica calado; perguntar de tempos em tempos detecta conexão morta.
            while True:
                writer.write(b"TALLY\r\nXMLTEXT vmix/streaming\r\n")
                await writer.drain()
                await asyncio.sleep(1.5)

        writer.write(b"SUBSCRIBE TALLY\r\n")
        poller = asyncio.create_task(poll())
        try:
            while True:
                line = (await asyncio.wait_for(reader.readline(), 5)).decode(errors="replace").strip()
                if not line:
                    if reader.at_eof():
                        return
                    continue
                if line.startswith("TALLY OK"):
                    pgm, pvw = parse_vmix_tally(line)
                    first = not self.connected
                    self.connected, self.detail = True, f"conectado em {host}"
                    self.update(pgm=pgm, pvw=pvw)
                    if first:
                        self.on_change()
                elif line.startswith("XMLTEXT OK"):
                    self.update(air=line.split()[-1].lower() == "true")
        finally:
            poller.cancel()
            writer.close()


# ---------------------------------------------------------------- OBS (obs-websocket v5)

def obs_auth(password, salt, challenge):
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest())
    return base64.b64encode(hashlib.sha256(secret + challenge.encode()).digest()).decode()


async def ws_connect(host, port):
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
    key = base64.b64encode(os.urandom(16)).decode()
    writer.write((f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                  "Sec-WebSocket-Protocol: obswebsocket.json\r\n\r\n").encode())
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
    if b" 101 " not in head.split(b"\r\n")[0]:
        raise OSError("o endereço não respondeu como um WebSocket do OBS")
    return reader, writer


def ws_frame(opcode, payload, mask=True):
    size = len(payload)
    head = bytearray([0x80 | opcode])
    bit = 0x80 if mask else 0
    if size < 126:
        head.append(bit | size)
    elif size < 65536:
        head += bytes([bit | 126]) + struct.pack(">H", size)
    else:
        head += bytes([bit | 127]) + struct.pack(">Q", size)
    if not mask:
        return bytes(head) + payload
    key = os.urandom(4)
    return bytes(head) + key + bytes(b ^ key[i % 4] for i, b in enumerate(payload))


async def ws_read(reader):
    """Devolve (fim, opcode, dados) de um quadro."""
    first, second = await reader.readexactly(2)
    size = second & 0x7F
    if size == 126:
        size = struct.unpack(">H", await reader.readexactly(2))[0]
    elif size == 127:
        size = struct.unpack(">Q", await reader.readexactly(8))[0]
    if size > 4 * 1024 * 1024:
        raise ValueError("mensagem grande demais")
    key = await reader.readexactly(4) if second & 0x80 else None
    data = await reader.readexactly(size)
    if key:
        data = bytes(b ^ key[i % 4] for i, b in enumerate(data))
    return bool(first & 0x80), first & 0x0F, data


class ObsSource(Source):
    label = "OBS"
    # Categorias de evento: cenas (4), saídas (64) e interface (1024, para o Modo Estúdio).
    EVENTS = 4 | 64 | 1024

    def __init__(self, settings, on_change):
        super().__init__(settings, on_change)
        self.studio = False
        self.program_scene = None
        self.preview_scene = None

    def publish_scenes(self):
        pgm = [self.program_scene] if self.program_scene else []
        pvw = [self.preview_scene] if self.studio and self.preview_scene else []
        self.update(pgm=pgm, pvw=pvw)

    async def session(self):
        host, port = self.settings.get("ip") or "127.0.0.1", int(self.settings.get("port") or 4455)
        self.detail = f"conectando em {host}:{port}"
        self.studio, self.program_scene, self.preview_scene = False, None, None
        reader, writer = await ws_connect(host, port)

        def send(op, data):
            writer.write(ws_frame(1, json.dumps({"op": op, "d": data}).encode()))

        def request(kind):
            send(6, {"requestType": kind, "requestId": kind})

        async def poll():
            while True:
                await asyncio.sleep(1.5)
                request("GetStreamStatus")
                request("GetCurrentProgramScene")
                if self.studio:
                    request("GetCurrentPreviewScene")
                await writer.drain()

        poller, buffer = None, b""
        try:
            while True:
                final, opcode, data = await asyncio.wait_for(ws_read(reader), 5)
                if opcode == 8:
                    code = struct.unpack(">H", data[:2])[0] if len(data) >= 2 else 0
                    raise OSError("senha do OBS errada ou em branco" if code == 4009 else f"o OBS fechou ({code})")
                if opcode == 9:
                    writer.write(ws_frame(10, data))
                    continue
                if opcode not in (0, 1):
                    continue
                buffer += data
                if not final:
                    continue
                message, buffer = json.loads(buffer), b""
                op, d = message["op"], message.get("d", {})
                if op == 0:  # Hello
                    identify = {"rpcVersion": 1, "eventSubscriptions": self.EVENTS}
                    auth = d.get("authentication")
                    if auth:
                        password = self.settings.get("password") or ""
                        identify["authentication"] = obs_auth(password, auth["salt"], auth["challenge"])
                    send(1, identify)
                elif op == 2:  # Identified
                    for kind in ("GetStudioModeEnabled", "GetSceneList", "GetCurrentProgramScene", "GetStreamStatus"):
                        request(kind)
                    poller = asyncio.create_task(poll())
                elif op == 7:
                    self.on_response(d, request)
                elif op == 5:
                    self.on_event(d.get("eventType"), d.get("eventData") or {}, request)
                await writer.drain()
        finally:
            if poller:
                poller.cancel()
            writer.close()

    def on_response(self, d, request):
        if not d.get("requestStatus", {}).get("result"):
            return
        kind, data = d.get("requestType"), d.get("responseData") or {}
        if kind == "GetStudioModeEnabled":
            self.studio = data["studioModeEnabled"]
            if self.studio:
                request("GetCurrentPreviewScene")
        elif kind == "GetSceneList":
            # Na API o índice 0 é a cena de baixo; aqui a ordem fica igual à da tela do OBS.
            ordered = sorted(data["scenes"], key=lambda s: s.get("sceneIndex", 0), reverse=True)
            self.scenes = [s["sceneName"] for s in ordered]
            self.on_change()
        elif kind == "GetCurrentProgramScene":
            self.program_scene = data.get("sceneName") or data.get("currentProgramSceneName")
            first = not self.connected
            self.connected, self.detail = True, "conectado"
            self.publish_scenes()
            if first:
                self.on_change()
        elif kind == "GetCurrentPreviewScene":
            self.preview_scene = data.get("sceneName") or data.get("currentPreviewSceneName")
            self.publish_scenes()
        elif kind == "GetStreamStatus":
            self.update(air=data.get("outputActive", False))

    def on_event(self, kind, data, request):
        if kind == "CurrentProgramSceneChanged":
            self.program_scene = data["sceneName"]
        elif kind == "CurrentPreviewSceneChanged":
            self.preview_scene = data["sceneName"]
        elif kind == "StudioModeStateChanged":
            self.studio = data["studioModeEnabled"]
            if self.studio:
                request("GetCurrentPreviewScene")
        elif kind == "StreamStateChanged":
            self.update(air=data.get("outputActive", False))
        elif kind in ("SceneListChanged", "SceneNameChanged"):
            request("GetSceneList")
            request("GetCurrentProgramScene")
            return
        self.publish_scenes()


# ---------------------------------------------------------------- ATEM

# Bits do cabeçalho (mesmos nomes da biblioteca ATEMbase em legacy/).
ACK_REQUEST, HELLO, ACK = 0x01, 0x02, 0x10


def atem_packet(flags, session, length=12, ack_id=0):
    out = bytearray(length)
    struct.pack_into(">HHH", out, 0, (flags << 11) | length, session, ack_id)
    return out


def atem_commands(data):
    """Separa os comandos de um pacote: [tamanho 2][reservado 2][nome 4][dados]."""
    pos = 12
    while pos + 8 <= len(data):
        size = struct.unpack_from(">H", data, pos)[0]
        if size < 8 or pos + size > len(data):
            return
        yield data[pos + 4:pos + 8], data[pos + 8:pos + size]
        pos += size


class AtemProtocol(asyncio.DatagramProtocol):
    def __init__(self):
        self.queue = asyncio.Queue()

    def datagram_received(self, data, address):
        self.queue.put_nowait(data)

    def error_received(self, error):
        self.queue.put_nowait(error)


class AtemSource(Source):
    """Uma única sessão UDP com o ATEM, só de leitura."""

    label = "ATEM"
    retry_seconds = 12.0  # tempo para o ATEM expirar a sessão antiga antes de abrir outra
    STALE_SECONDS = 2.0
    TIMEOUT_SECONDS = 5.0

    def __init__(self, settings, on_change):
        super().__init__(settings, on_change)
        self.last_packet = 0.0

    @property
    def ready(self):
        return self.connected and time.monotonic() - self.last_packet < self.STALE_SECONDS

    def on_command(self, name, data):
        if name == b"TlIn" and len(data) >= 2:
            count = struct.unpack_from(">H", data)[0]
            flags = data[2:2 + count]
            first = not self.connected
            self.connected, self.detail = True, f"conectado em {self.settings.get('ip')}"
            self.update(pgm=[i for i, f in enumerate(flags, 1) if f & 1],
                        pvw=[i for i, f in enumerate(flags, 1) if f & 2])
            if first:
                self.on_change()
        elif name == b"StRS" and len(data) >= 2:
            self.update(air=struct.unpack_from(">H", data)[0] & 0x04)

    async def session(self):
        host, port = self.settings.get("ip"), int(self.settings.get("port") or 9910)
        if not host:
            raise OSError("informe o IP do ATEM")
        self.detail = f"conectando em {host}"
        loop = asyncio.get_running_loop()
        transport, protocol = await loop.create_datagram_endpoint(AtemProtocol, remote_addr=(host, port))
        try:
            hello = atem_packet(HELLO, 0x53AB, 20)
            hello[9], hello[12] = 0x3A, 0x01
            transport.sendto(hello)
            last_id = 0  # último pacote do ATEM recebido em ordem
            while True:
                data = await asyncio.wait_for(protocol.queue.get(), self.TIMEOUT_SECONDS)
                if isinstance(data, Exception):
                    raise data
                if len(data) < 12:
                    continue
                word, session = struct.unpack_from(">HH", data)
                flags, length = word >> 11, word & 0x07FF
                if length != len(data):
                    continue
                self.last_packet = time.monotonic()
                if flags & HELLO:
                    if len(data) > 12 and data[12] == 3:
                        raise OSError("o ATEM está sem vaga para mais conexões")
                    reply = atem_packet(ACK, session)
                    reply[9] = 0x03
                    transport.sendto(reply)
                    continue
                if flags & ACK_REQUEST:
                    packet_id = struct.unpack_from(">H", data, 10)[0]
                    if packet_id == (last_id + 1) % 0x8000:
                        last_id = packet_id
                        for name, body in atem_commands(data):
                            self.on_command(name, body)
                    # Confirma só até onde chegou em ordem: o ATEM reenvia o que faltou.
                    transport.sendto(atem_packet(ACK, session, ack_id=last_id))
        finally:
            transport.close()


SOURCES = {"sim": SimSource, "atem": AtemSource, "vmix": VmixSource, "obs": ObsSource}
