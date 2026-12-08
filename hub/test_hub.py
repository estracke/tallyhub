"""Testes do hub com equipamentos de mentira: python -m unittest discover -s hub"""
import asyncio
import base64
import hashlib
import io
import json
import ssl
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path

import atualiza
import bandeja
from firmware_tally import TallyUpdates
from fontes import (ACK, ACK_REQUEST, HELLO, AtemSource, ObsSource, VmixSource, atem_packet, obs_auth,
                    parse_vmix_tally, ws_frame, ws_read)
from hub import DEFAULTS, Hub, Listener, merge, validate
from rede import TALLY_TIMEOUT, Tallies, open_socket


async def until(condition, seconds=4):
    for _ in range(int(seconds / 0.02)):
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("a condição não aconteceu a tempo")


async def stop(task):
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


# ---------------------------------------------------------------- tallys na rede

class FakeTally(asyncio.DatagramProtocol):
    def __init__(self):
        self.received = []

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, address):
        self.received.append(json.loads(data))

    def hello(self, ident, camera=1, **extra):
        self.transport.sendto(json.dumps(dict({"v": 1, "id": ident, "cam": camera}, **extra)).encode())


class TalliesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.count = 0
        self.tallies = Tallies(self.message)
        sock = open_socket("127.0.0.1", 0)
        self.port = sock.getsockname()[1]
        loop = asyncio.get_running_loop()
        self.transport, _ = await loop.create_datagram_endpoint(lambda: self.tallies, sock=sock)

    async def asyncTearDown(self):
        self.transport.close()

    def message(self):
        self.count += 1
        return json.dumps({"v": 1, "seq": self.count}).encode()

    async def tally(self):
        loop = asyncio.get_running_loop()
        transport, tally = await loop.create_datagram_endpoint(FakeTally, remote_addr=("127.0.0.1", self.port))
        self.addCleanup(transport.close)
        return tally

    async def test_apresentacao_recebe_o_estado_na_hora(self):
        tally = await self.tally()
        tally.hello("aabb", 3, name="Grua", rssi=-50, board="d1_mini", fw="1.2.0", free=600000)
        await until(lambda: tally.received)
        self.assertEqual(self.tallies.listing(),
                         [{"id": "aabb", "ip": "127.0.0.1", "cam": 3, "name": "Grua", "rssi": -50,
                           "board": "d1_mini", "fw": "1.2.0", "free": 600000}])
        tally.hello("aabb", 3)  # repetida: não responde de novo, espera o batimento
        await asyncio.sleep(0.05)
        self.assertEqual(len(tally.received), 1)
        self.tallies.publish()
        await until(lambda: len(tally.received) == 2)

    async def test_ignora_o_que_nao_e_tally(self):
        tally = await self.tally()
        for junk in (b"lixo", b"[1]", b'{"v":2,"id":"a","cam":1}', b'{"v":1,"id":5,"cam":1}', b'{"v":1,"id":"a","cam":0}'):
            tally.transport.sendto(junk)
        await asyncio.sleep(0.1)
        self.assertEqual((self.tallies.listing(), tally.received), ([], []))

    async def test_tally_que_some_nao_deixa_o_hub_surdo(self):
        gone = await self.tally()
        gone.hello("some")
        await until(lambda: gone.received)
        gone.transport.close()
        for _ in range(3):  # envia para a porta fechada, como a um tally desligado
            self.tallies.publish()
            await asyncio.sleep(0.05)
        new = await self.tally()
        new.hello("novo", 2)
        await until(lambda: new.received)

    async def test_expira_quem_parou_de_chamar(self):
        tally = await self.tally()
        tally.hello("aabb")
        await until(lambda: self.tallies.listing())
        self.tallies.online["aabb"]["seen"] -= TALLY_TIMEOUT + 1
        self.tallies.publish()
        self.assertEqual(self.tallies.listing(), [])


# ---------------------------------------------------------------- hub

class HubTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Path(self.folder.name) / "config.json")
        self.hub.config["cameras"] = 4  # os testes não dependem do valor inicial
        self.hub.firmware.version = ""  # nem de haver programa de tally gerado nesta pasta
        self.hub.start_source()

    async def asyncTearDown(self):
        await stop(self.hub.task)
        self.folder.cleanup()

    def post(self, path, data, kind="application/json"):
        return self.hub.respond("POST", path, {"content-type": kind}, json.dumps(data).encode())

    async def test_simulador_publica_o_protocolo(self):
        message = json.loads(self.hub.payload())
        self.assertEqual(message, {"v": 1, "seq": 1, "air": False, "src": "Simulador",
                                   "t": {"1": "pgm", "2": "pvw", "3": "off", "4": "off"}})
        self.post("/api/sim", {"action": "cut"})
        self.assertEqual(self.hub.states()["2"], "pgm")
        self.post("/api/sim", {"action": "mute"})
        self.assertFalse(self.hub.source.ready)
        silent = json.loads(self.hub.payload())  # o hub continua presente, mas sem cores
        self.assertNotIn("t", silent)
        self.assertEqual(silent["src"], "Simulador")

    async def test_versao_e_procura_de_atualizacao(self):
        status = self.hub.status()
        self.assertEqual((status["version"], status["update"]), (atualiza.VERSION, None))
        self.assertTrue(self.post("/api/update/check", {})[0].startswith("404"))  # sem a janela não há quem procure

        class Fake:
            asked = 0

            def check(self):
                self.asked += 1

            def status(self):
                return {"new": "9.0.0", "checked": True, "checking": False}

        self.hub.updates = Fake()
        self.assertTrue(self.post("/api/update/check", {})[0].startswith("200"))
        self.assertEqual((self.hub.updates.asked, self.hub.status()["update"]["new"]), (1, "9.0.0"))

    async def test_inicio_com_o_windows(self):
        self.assertIsNone(self.hub.status()["autostart"])  # fora do programa instalado não aparece
        code, _, _ = self.post("/api/autostart", {"enabled": False})
        self.assertTrue(code.startswith("404"))
        calls = []
        self.hub.startup = calls.append
        self.assertTrue(self.hub.status()["autostart"])  # vem ligado
        self.post("/api/autostart", {"enabled": False})
        self.assertEqual((calls, self.hub.status()["autostart"]), ([False], False))
        self.assertFalse(Hub(self.hub.config_path).config["autostart"])
        self.post("/api/config", {"source": "sim"})
        self.assertFalse(self.hub.config["autostart"])  # salvar a fonte não religa

    async def test_escolha_da_placa(self):
        self.hub.adapters = lambda: [{"ip": "192.168.1.10", "name": "Ethernet"}, {"ip": "10.0.0.5", "name": "VPN"}]
        listener = Listener(self.hub, "0.0.0.0", 0)
        self.assertEqual(listener.wanted(), "0.0.0.0")
        self.post("/api/config", {"source": "sim", "network": "10.0.0.5"})
        self.assertEqual(listener.wanted(), "10.0.0.5")
        self.post("/api/config", {"source": "sim", "network": "172.16.0.9"})  # placa que não existe agora
        self.assertEqual((self.hub.config["network"], listener.wanted()), ("172.16.0.9", "0.0.0.0"))
        code, _, _ = self.post("/api/config", {"source": "sim", "network": "nao-e-ip"})
        self.assertTrue(code.startswith("400"))
        self.post("/api/config", {"source": "sim", "network": ""})
        self.assertEqual(self.hub.config["network"], "")

    async def test_troca_de_placa_sem_reiniciar(self):
        self.hub.adapters = lambda: [{"ip": "127.0.0.1", "name": "Teste"}]
        listener = Listener(self.hub, "0.0.0.0", 0)
        await listener.open("0.0.0.0")
        try:
            self.hub.config["network"] = "127.0.0.1"
            await listener.update()
            self.assertEqual((listener.bound, self.hub.listening), ("127.0.0.1", "127.0.0.1"))
            self.hub.config["network"] = ""
            await listener.update()
            self.assertEqual((listener.bound, self.hub.listening), ("0.0.0.0", ""))
        finally:
            listener.close()

    async def test_recusa_formulario_de_outro_site(self):
        code, _, _ = self.post("/api/config", {"source": "obs"}, kind="text/plain")
        self.assertTrue(code.startswith("415"))
        self.assertEqual(self.hub.config["source"], "sim")

    async def test_salva_sem_expor_a_senha(self):
        code, _, _ = self.post("/api/config", {"source": "obs", "obs": {"ip": "127.0.0.1", "port": 1, "password": "segredo"}})
        self.assertTrue(code.startswith("200"))
        self.assertIn("segredo", self.hub.config_path.read_text(encoding="utf-8"))
        self.assertNotIn("segredo", json.dumps(self.hub.status()))
        self.assertTrue(self.hub.status()["config"]["obs"]["has_password"])

    def test_senha_nao_vai_para_outro_endereco(self):
        current = merge(DEFAULTS, {"obs": {"password": "segredo"}})
        same = validate(current, {"source": "obs", "obs": {"ip": "127.0.0.1", "password": ""}})
        self.assertEqual(same["obs"]["password"], "segredo")
        moved = validate(current, {"source": "obs", "obs": {"ip": "10.0.0.9", "password": ""}})
        self.assertEqual(moved["obs"]["password"], "")

    def test_valida_os_campos(self):
        for bad in ({"source": "x"}, {"source": "sim", "cameras": 0}, {"source": "obs", "obs": {"port": "abc"}}):
            with self.assertRaises(ValueError):
                validate(DEFAULTS, bad)
        self.assertEqual(validate(DEFAULTS, {"source": "atem", "map": {"atem": {"1": "5", "2": ""}}})["map"]["atem"], {"1": 5})

    async def test_mapa_de_cameras(self):
        self.hub.config["map"]["atem"] = {"1": 5}
        self.hub.config["source"] = "atem"
        self.hub.source.pgm, self.hub.source.pvw = {5}, {2}
        self.assertEqual(self.hub.states(), {"1": "pgm", "2": "pvw", "3": "off", "4": "off"})
        self.hub.config["source"] = "obs"
        self.hub.source.scenes = ["Abertura", "Mesa"]
        self.hub.source.pgm, self.hub.source.pvw = {"Mesa"}, set()
        self.assertEqual(self.hub.states(), {"1": "off", "2": "pgm", "3": "off", "4": "off"})


# ---------------------------------------------------------------- atualização

def fake_github(files):
    return lambda url: io.BytesIO(files[url])


class UpdateTest(unittest.TestCase):
    INSTALLER = b"instalador de mentira"

    def release(self, version="1.2.0", sha256=None):
        manifest = {"version": version, "sha256": sha256 or hashlib.sha256(self.INSTALLER).hexdigest()}
        return {atualiza.LATEST: json.dumps(manifest).encode(),
                f"{atualiza.DOWNLOADS}v{version}/HubDeTally-Instalar-{version}.exe": self.INSTALLER}

    def test_leva_certificados_proprios_sem_desligar_a_conferencia(self):
        context = atualiza.ssl_context()
        self.assertEqual((context.verify_mode, context.check_hostname), (ssl.CERT_REQUIRED, True))
        if atualiza.certifi:  # vale mesmo num Windows que ainda não guardou os certificados raiz
            self.assertGreater(context.cert_store_stats()["x509_ca"], 100)

    def test_so_oferece_versao_mais_nova(self):
        self.assertEqual(atualiza.check("1.1.9", fake_github(self.release()))["version"], "1.2.0")
        for current in ("1.2.0", "1.10.0", "2.0.0"):
            self.assertIsNone(atualiza.check(current, fake_github(self.release())))

    def test_recusa_aviso_de_versao_estranho(self):
        for broken in (self.release(version="teste"), self.release(version="1.2.0/../x"), self.release(sha256="abc")):
            self.assertIsNone(atualiza.check("1.0.0", fake_github(broken)))
    def test_baixa_e_confere(self):
        github = fake_github(self.release())
        info = atualiza.check("1.0.0", github)
        with tempfile.TemporaryDirectory() as folder:
            saved = atualiza.download(info, folder, github)
            self.assertEqual((saved.name, saved.read_bytes()), ("HubDeTally-Instalar-1.2.0.exe", self.INSTALLER))
            with self.assertRaises(OSError):
                atualiza.download(dict(info, sha256="0" * 64), folder, github)
            self.assertFalse(saved.exists())  # não deixa o arquivo errado


# ---------------------------------------------------------------- vMix

class VmixTest(unittest.IsolatedAsyncioTestCase):
    def test_linha_de_tally(self):
        self.assertEqual(parse_vmix_tally("TALLY OK 0120"), ({2}, {3}))
        self.assertEqual(parse_vmix_tally("TALLY OK"), (set(), set()))

    async def test_conecta_e_esquece_o_estado_ao_cair(self):
        writers = []

        async def fake(reader, writer):
            writers.append(writer)
            while line := await reader.readline():
                if line.strip() == b"TALLY":
                    writer.write(b"VERSION OK 27\r\nTALLY OK 120\r\n")
                elif line.startswith(b"XMLTEXT"):
                    writer.write(b"XMLTEXT OK True\r\n")

        server = await asyncio.start_server(fake, "127.0.0.1", 0)
        source = VmixSource({"ip": "127.0.0.1", "port": server.sockets[0].getsockname()[1]}, lambda: None)
        task = asyncio.create_task(source.run())
        try:
            await until(lambda: source.ready and source.air)
            self.assertEqual((source.pgm, source.pvw), ({1}, {2}))
            writers[0].close()
            await until(lambda: not source.ready)
            self.assertEqual((source.pgm, source.pvw, source.air), (set(), set(), False))
        finally:
            await stop(task)
            server.close()


# ---------------------------------------------------------------- OBS

class ObsTest(unittest.IsolatedAsyncioTestCase):
    def test_autenticacao(self):
        secret = base64.b64encode(hashlib.sha256(b"senhasal").digest())
        expected = base64.b64encode(hashlib.sha256(secret + b"desafio").digest()).decode()
        self.assertEqual(obs_auth("senha", "sal", "desafio"), expected)

    async def fake_obs(self, password):
        self.events = None

        async def handle(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\n")

            def send(op, data):
                writer.write(ws_frame(1, json.dumps({"op": op, "d": data}).encode(), mask=False))

            send(0, {"rpcVersion": 1, "authentication": {"challenge": "c", "salt": "s"}})
            replies = {
                "GetStudioModeEnabled": {"studioModeEnabled": True},
                "GetSceneList": {"scenes": [{"sceneName": "Baixo", "sceneIndex": 0}, {"sceneName": "Topo", "sceneIndex": 1}]},
                "GetCurrentProgramScene": {"sceneName": "Topo"},
                "GetCurrentPreviewScene": {"sceneName": "Baixo"},
                "GetStreamStatus": {"outputActive": False},
            }
            try:
                while True:
                    _, opcode, data = await ws_read(reader)
                    if opcode != 1:
                        continue
                    message = json.loads(data)
                    if message["op"] == 1:
                        if message["d"].get("authentication") != obs_auth(password, "s", "c"):
                            writer.write(ws_frame(8, struct.pack(">H", 4009), mask=False))
                            return
                        send(2, {"negotiatedRpcVersion": 1})
                        self.events = send
                    elif message["op"] == 6:
                        kind = message["d"]["requestType"]
                        send(7, {"requestType": kind, "requestStatus": {"result": True}, "responseData": replies[kind]})
                        if kind == "GetCurrentProgramScene":
                            replies[kind] = {"sceneName": replies[kind]["sceneName"]}
            except (asyncio.IncompleteReadError, OSError):
                pass

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        self.addCleanup(server.close)
        return server.sockets[0].getsockname()[1]

    async def test_cenas_com_modo_estudio(self):
        port = await self.fake_obs("certa")
        source = ObsSource({"ip": "127.0.0.1", "port": port, "password": "certa"}, lambda: None)
        task = asyncio.create_task(source.run())
        try:
            await until(lambda: source.ready and source.pvw == {"Baixo"})
            self.assertEqual(source.pgm, {"Topo"})
            self.assertEqual(source.scenes, ["Topo", "Baixo"])
            self.events(5, {"eventType": "StreamStateChanged", "eventData": {"outputActive": True}})
            await until(lambda: source.air)
            self.events(5, {"eventType": "StudioModeStateChanged", "eventData": {"studioModeEnabled": False}})
            await until(lambda: source.pvw == set())
        finally:
            await stop(task)

    async def test_senha_errada(self):
        port = await self.fake_obs("certa")
        source = ObsSource({"ip": "127.0.0.1", "port": port, "password": "errada"}, lambda: None)
        task = asyncio.create_task(source.run())
        try:
            await until(lambda: source.reconnects > 0)
            self.assertFalse(source.ready)
            self.assertIn("senha", source.detail)
        finally:
            await stop(task)


# ---------------------------------------------------------------- ATEM

def command(name, data):
    return struct.pack(">HH", 8 + len(data), 0) + name + data


def atem_data(packet_id, *commands):
    body = b"".join(commands)
    out = atem_packet(ACK_REQUEST, 0x8001, 12 + len(body))
    struct.pack_into(">H", out, 10, packet_id)
    out[12:] = body
    return bytes(out)


class FakeAtem(asyncio.DatagramProtocol):
    def __init__(self, full=False):
        self.full, self.acks, self.hellos, self.client = full, [], 0, None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, address):
        self.client = address
        word, _, ack_id = struct.unpack_from(">HHH", data)
        if word >> 11 & HELLO:
            self.hellos += 1
            reply = atem_packet(HELLO, 0x53AB, 20)
            reply[12] = 3 if self.full else 2
            self.transport.sendto(bytes(reply), address)
        elif word >> 11 & ACK:
            self.acks.append(ack_id)

    def send(self, data):
        self.transport.sendto(data, self.client)


class AtemTest(unittest.IsolatedAsyncioTestCase):
    async def start(self, full=False):
        loop = asyncio.get_running_loop()
        transport, fake = await loop.create_datagram_endpoint(lambda: FakeAtem(full), local_addr=("127.0.0.1", 0))
        self.addCleanup(transport.close)
        port = transport.get_extra_info("sockname")[1]
        source = AtemSource({"ip": "127.0.0.1", "port": port}, lambda: None)
        task = asyncio.create_task(source.run())
        self.addAsyncCleanup(stop, task)
        return fake, source

    async def test_le_o_tally_e_confirma_em_ordem(self):
        fake, source = await self.start()
        await until(lambda: fake.acks == [0])
        tally = command(b"TlIn", struct.pack(">H", 4) + bytes([1, 2, 0, 0]))
        fake.send(atem_data(1, tally))
        await until(lambda: source.ready)
        self.assertEqual((source.pgm, source.pvw), ({1}, {2}))
        # Pacote 3 antes do 2: não aplica e continua confirmando só até o 1.
        fake.send(atem_data(3, command(b"TlIn", struct.pack(">H", 4) + bytes([0, 0, 1, 0]))))
        await until(lambda: len(fake.acks) == 3)
        self.assertEqual((fake.acks[-1], source.pgm), (1, {1}))
        fake.send(atem_data(2, command(b"StRS", struct.pack(">H", 4))))
        await until(lambda: source.air and len(fake.acks) == 4)  # a confirmação chega depois do estado
        self.assertEqual(fake.acks[-1], 2)
        self.assertEqual(fake.hellos, 1)  # uma sessão só

    async def test_silencio_do_atem_para_de_valer(self):
        fake, source = await self.start()
        await until(lambda: fake.acks == [0])
        fake.send(atem_data(1, command(b"TlIn", struct.pack(">H", 1) + bytes([1]))))
        await until(lambda: source.ready)
        source.last_packet -= source.STALE_SECONDS
        self.assertFalse(source.ready)

    async def test_atem_lotado(self):
        _, source = await self.start(full=True)
        await until(lambda: source.reconnects > 0)
        self.assertIn("vaga", source.detail)
        self.assertGreaterEqual(source.retry_seconds, 10)


# ---------------------------------------------------------------- atualização dos tallys

IMAGE = bytes(range(256)) * 40


class TallyUpdateTest(unittest.IsolatedAsyncioTestCase):
    """A câmera 1 do simulador começa no programa e a 2 no preview; 3 e 4 estão livres."""

    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        folder = Path(self.folder.name)
        (folder / "d1.bin").write_bytes(IMAGE)
        (folder / "firmware.json").write_text(json.dumps({"version": "1.2.0", "boards": {"d1_mini": "d1.bin"}}))
        self.requests = []
        self.answers = []  # uma por envio: (código, texto, volta com a versão nova?)
        self.server = await asyncio.start_server(self.fake_tally, "127.0.0.1", 0)
        self.hub = Hub(folder / "config.json")
        self.hub.config["cameras"] = 4
        self.hub.firmware = TallyUpdates(self.hub, folder, self.server.sockets[0].getsockname()[1])
        self.hub.firmware.return_seconds = 0.4
        self.hub.start_source()

    async def asyncTearDown(self):
        await stop(self.hub.task)
        if self.hub.firmware.task:
            await stop(self.hub.firmware.task)
        self.server.close()
        self.folder.cleanup()

    async def fake_tally(self, reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode().split("\r\n")
        headers = dict(line.lower().split(": ", 1) for line in head[1:] if line)
        body = await reader.readexactly(int(headers["content-length"]))
        self.requests.append((head[0], headers, body))
        code, text, returns = self.answers.pop(0) if self.answers else (200, "ok", True)
        if returns:
            self.hub.tallies.online[self.hub.firmware.current["id"]]["fw"] = "1.2.0"
        data = text.encode()
        writer.write(f"HTTP/1.1 {code} X\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data)
        await writer.drain()
        writer.close()

    def add(self, ident, camera, **extra):
        tally = {"id": ident, "cam": camera, "name": "", "rssi": -50, "board": "d1_mini", "fw": "1.1.0",
                 "free": 600000}
        self.hub.tallies.online[ident] = dict(dict(tally, **extra), address=("127.0.0.1", 7412), seen=time.monotonic())

    async def update(self, data):
        code, _, body = self.hub.respond("POST", "/api/tallies/update", {"content-type": "application/json"},
                                         json.dumps(data).encode())
        if code.startswith("200"):
            await self.hub.firmware.task
        return code, json.loads(body)

    def shown(self, ident):
        return next(t for t in self.hub.status()["tallies"] if t["id"] == ident)

    async def test_o_tally_fica_sabendo_a_versao_do_hub(self):
        self.assertEqual(json.loads(self.hub.payload())["fw"], "1.2.0")

    async def test_envia_o_programa_conferido(self):
        self.add("aa", 3)
        self.assertEqual((self.shown("aa")["new"], self.shown("aa")["warning"]), ("1.2.0", ""))
        await self.update({"id": "aa"})
        line, headers, body = self.requests[0]
        self.assertEqual(line, f"POST /update?size={len(IMAGE)}&md5={hashlib.md5(IMAGE).hexdigest()} HTTP/1.1")
        self.assertEqual(headers["x-tally-hub"], "1")
        self.assertIn(b"\r\n\r\n" + IMAGE + b"\r\n------hubdetally--", body)
        self.assertEqual((self.shown("aa")["progress"], self.shown("aa")["new"]), ("atualizado", ""))

    async def test_para_tudo_se_um_nao_voltar(self):
        self.add("aa", 3)
        self.add("bb", 4)
        self.answers = [(200, "ok", False)]
        await self.update({"all": True})
        self.assertEqual(len(self.requests), 1)
        self.assertIn("não voltou", self.shown("aa")["progress"])
        self.assertIn("parei no anterior", self.shown("bb")["progress"])
        del self.hub.tallies.online["aa"]  # sumiu da rede: continua na lista para ser conferido
        self.assertFalse(self.shown("aa")["online"])

    async def test_recusa_do_tally_passa_ao_proximo(self):
        self.add("aa", 3)
        self.add("bb", 4)
        self.answers = [(409, "o tally está no ar", False)]
        await self.update({"all": True})
        self.assertEqual(self.shown("aa")["progress"], "o tally recusou: o tally está no ar")
        self.assertEqual(self.shown("bb")["progress"], "atualizado")

    async def test_em_uso_so_atualiza_com_confirmacao(self):
        self.add("pgm", 1)
        self.add("pvw", 2)
        self.add("fraco", 3, rssi=-80)
        self.add("cheio", 4, free=100)
        for ident, text in (("pgm", "NO AR"), ("pvw", "preview"), ("fraco", "fraco")):
            self.assertIn(text, self.shown(ident)["warning"])
            self.assertEqual(self.shown(ident)["blocked"], "")
        self.assertIn("espaço", self.shown("cheio")["blocked"])
        await self.update({"all": True})  # sem confirmação, nada sai
        self.assertEqual(self.requests, [])
        self.assertIn("NO AR", self.shown("pgm")["progress"])
        await self.update({"all": True, "confirmed": ["pvw", "cheio"]})  # só o confirmado que dá para enviar
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.shown("pvw")["progress"], "atualizado")
        self.assertIn("espaço", self.shown("cheio")["progress"])

    async def test_no_programa_confirmado_o_tally_recebe_que_esta_livre(self):
        sent = []

        class Network:
            def sendto(self, data, address):
                sent.append(json.loads(data)["t"]["1"])

        self.hub.tallies.transport = Network()
        self.hub.firmware.free_seconds = 0.05
        self.add("pgm", 1)
        self.hub.tallies.publish()
        await self.update({"id": "pgm", "confirmed": ["pgm"]})
        self.assertEqual(self.shown("pgm")["progress"], "atualizado")
        self.assertEqual(sent, ["pgm", "off", "off"])  # antes, e as duas vezes logo antes do envio
        self.hub.tallies.publish()
        self.assertEqual(sent[-1], "pgm")  # depois volta a cor de verdade

    async def test_aviso_de_transmissao_no_ar(self):
        self.add("livre", 3)
        self.hub.source.command("air", None)
        self.assertEqual(self.shown("livre")["warning"], "há transmissão no ar")
        await self.update({"id": "livre"})
        self.assertEqual(self.requests, [])
        code, _ = await self.update({"id": "livre", "confirmed": "livre"})
        self.assertTrue(code.startswith("400"))

    async def test_quem_nao_pode_ser_atualizado_por_aqui(self):
        self.add("antigo", 3, fw="", board="", free=0)
        self.add("outra", 4, board="esp99")
        self.add("emdia", 4, fw="1.2.0")
        self.assertIn("cabo", self.shown("antigo")["note"])
        self.assertIn("placa", self.shown("outra")["note"])
        self.assertEqual([t["new"] for t in self.hub.status()["tallies"]], ["", "", ""])
        for data in ({"all": True}, {"id": "emdia"}, {}):
            code, _ = await self.update(data)
            self.assertTrue(code.startswith("400"))

    async def test_hub_sem_o_programa_continua_funcionando(self):
        self.hub.firmware = TallyUpdates(self.hub, Path(self.folder.name) / "nada")
        self.add("aa", 3)
        self.assertEqual(self.hub.status()["firmware"], {"version": "", "busy": False})
        self.assertEqual((self.shown("aa")["new"], self.shown("aa")["note"]), ("", ""))


# ---------------------------------------------------------------- ícone ao lado do relógio

@unittest.skipUnless(sys.platform == "win32", "só no Windows")
class TrayTest(unittest.TestCase):
    def test_outro_hub_aberto_traz_a_janela_de_volta(self):
        name = bandeja.CLASS_NAME + "Unitario"  # não conversa com um hub que esteja aberto
        tray = bandeja.Tray("teste", Path(__file__).with_name("tally.ico"), name)
        self.assertTrue(tray.start_and_wait())
        try:
            tray.set_tip("outro texto")
            self.assertTrue(bandeja.show_running_hub(name))
            self.assertEqual(tray.requests.get(timeout=3), "show")
        finally:
            tray.stop()
        self.assertFalse(tray.is_alive())


if __name__ == "__main__":
    unittest.main()
