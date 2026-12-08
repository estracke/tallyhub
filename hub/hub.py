"""Hub de tally: uma conexão com o ATEM, vMix ou OBS e o estado repassado aos tallys pela rede.

    python hub/hub.py                         página em http://<ip-deste-pc>:8080
    python hub/app.py                         o mesmo, com janela (é o que o instalador usa)

Usa apenas a biblioteca padrão do Python.
"""
import argparse
import asyncio
import ipaddress
import json
from pathlib import Path

from atualiza import VERSION
from firmware_tally import TallyUpdates
from fontes import SOURCES, SimSource
from rede import HUB_PORT, Tallies, adapters, log, open_socket

PAGE = Path(__file__).with_name("pagina.html")
MAX_CAMERAS = 20
BEAT_SECONDS = 0.5

DEFAULTS = {
    "source": "sim",
    "autostart": True,  # abrir junto com o Windows (só vale no programa instalado)
    "network": "",      # IP em que o hub atende os tallys; vazio = todas as placas
    "cameras": 8,
    "atem": {"ip": ""},
    "vmix": {"ip": "127.0.0.1"},
    "obs": {"ip": "127.0.0.1", "port": 4455, "password": ""},
    "map": {"atem": {}, "vmix": {}, "obs": {}},
}


def merge(base, extra):
    out = json.loads(json.dumps(base))
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        else:
            out[key] = value
    return out


def validate(current, new):
    """Aplica o formulário da página sobre a configuração atual. Levanta ValueError se algo for inválido."""
    config = merge(current, {})
    if new.get("source") not in SOURCES:
        raise ValueError("fonte desconhecida")
    config["source"] = new["source"]
    cameras = int(new.get("cameras", config["cameras"]))
    if not 1 <= cameras <= MAX_CAMERAS:
        raise ValueError(f"quantidade de câmeras deve ser de 1 a {MAX_CAMERAS}")
    config["cameras"] = cameras
    if "network" in new:
        network = str(new["network"]).strip()
        config["network"] = str(ipaddress.IPv4Address(network)) if network else ""

    for name in ("atem", "vmix", "obs"):
        if "ip" in new.get(name, {}):
            config[name]["ip"] = str(new[name]["ip"]).strip()
    obs = new.get("obs", {})
    if "port" in obs:
        port = int(obs["port"])
        if not 1 <= port <= 65535:
            raise ValueError("porta do OBS inválida")
        config["obs"]["port"] = port
    # A senha nunca vai para a página. Em branco mantém, a menos que o endereço tenha mudado.
    if obs.get("password"):
        config["obs"]["password"] = str(obs["password"])
    elif obs.get("clear_password") or config["obs"]["ip"] != current["obs"]["ip"]:
        config["obs"]["password"] = ""

    for name, mapping in new.get("map", {}).items():
        if name not in config["map"]:
            continue
        clean = {}
        for camera, value in mapping.items():
            if value in ("", None):
                continue
            clean[str(int(camera))] = str(value) if name == "obs" else int(value)
        config["map"][name] = clean
    return config


class Hub:
    def __init__(self, config_path):
        self.config_path = Path(config_path)
        self.tallies = Tallies(self.payload)
        self.firmware = TallyUpdates(self)  # programa dos tallys que veio junto com o hub
        self.tallies.adjust = self.adjust
        self.changed = asyncio.Event()
        self.seq = 0
        self.source = None
        self.task = None
        self.adapters = adapters      # placas de rede deste PC
        self.listening = ""           # IP em que os tallys estão sendo atendidos; vazio = todas as placas
        self.network_changed = asyncio.Event()
        self.startup = None  # registra a abertura junto com o Windows; só existe no programa instalado
        self.updates = None  # procura versões novas do hub; só existe com a janela
        try:
            saved = json.loads(self.config_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            saved = {}
        except ValueError:
            log("config.json corrompido: usando o padrão")
            saved = {}
        self.config = merge(DEFAULTS, saved)

    def save(self):
        temporary = self.config_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.config, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.config_path)

    def start_source(self):
        if self.task:
            self.task.cancel()
        name = self.config["source"]
        settings = dict(self.config.get(name, {}), cameras=self.config["cameras"])
        self.source = SOURCES[name](settings, self.changed.set)
        self.task = asyncio.create_task(self.source.run())
        log(f"fonte: {self.source.label}")
        self.changed.set()

    def input_for(self, camera):
        """Qual entrada (ou cena, no OBS) corresponde à câmera."""
        name = self.config["source"]
        chosen = self.config["map"].get(name, {}).get(str(camera))
        if chosen not in (None, ""):
            return chosen
        if name == "obs":
            scenes = self.source.scenes
            return scenes[camera - 1] if camera <= len(scenes) else None
        return camera

    def states(self):
        out = {}
        for camera in range(1, self.config["cameras"] + 1):
            entry = self.input_for(camera)
            out[str(camera)] = ("pgm" if entry in self.source.pgm else
                                "pvw" if entry in self.source.pvw else "off")
        return out

    def payload(self):
        """Pacote para os tallys. Sem dados atuais da fonte, vai sem as cores."""
        self.seq += 1
        message = {"v": 1, "seq": self.seq, "src": self.source.label}
        if self.firmware.version:
            message["fw"] = self.firmware.version  # o tally mostra na página se está atrasado
        if self.source.ready:
            message.update(air=self.source.air, t=self.states())
        return json.dumps(message, separators=(",", ":")).encode()

    def adjust(self, tally, data):
        """O tally que está sendo atualizado a pedido, mesmo no ar, recebe a própria câmera como livre."""
        if tally["id"] != self.firmware.freed:
            return data
        message = json.loads(data)
        if "t" in message:
            message["t"][str(tally["cam"])] = "off"
        return json.dumps(message, separators=(",", ":")).encode()

    async def publish_forever(self):
        """Envia quando muda e a cada meio segundo."""
        while True:
            self.changed.clear()
            self.tallies.publish()
            try:
                await asyncio.wait_for(self.changed.wait(), BEAT_SECONDS)
            except asyncio.TimeoutError:
                pass

    def set_autostart(self, enabled):
        self.startup(enabled)
        self.config["autostart"] = bool(enabled)
        self.save()

    def status(self):
        config = merge(self.config, {})
        config["obs"]["has_password"] = bool(config["obs"].pop("password", ""))
        source = self.source
        return {
            "config": config,
            "source": {"name": source.label, "ready": source.ready, "detail": source.detail,
                       "reconnects": source.reconnects, "air": source.air,
                       "pgm": sorted(source.pgm), "pvw": sorted(source.pvw),
                       "muted": getattr(source, "muted", False), "scenes": source.scenes},
            "states": self.states() if source.ready else {},
            "adapters": self.adapters(),
            "listening": self.listening,
            "autostart": self.config["autostart"] if self.startup else None,
            "version": VERSION,
            "update": self.updates.status() if self.updates else None,
            "tallies": self.firmware.listing(),
            "firmware": {"version": self.firmware.version, "busy": self.firmware.busy},
        }

    # ---- página web ----

    async def handle_http(self, reader, writer):
        try:
            head = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)).decode("latin-1")
            lines = head.split("\r\n")
            method, path = lines[0].split()[:2]
            headers = {k.strip().lower(): v.strip() for k, v in
                       (line.split(":", 1) for line in lines[1:] if ":" in line)}
            size = int(headers.get("content-length", 0))
            if size > 64 * 1024:
                return
            body = await asyncio.wait_for(reader.readexactly(size), 5) if size else b""
            code, kind, content = self.respond(method, path, headers, body)
            writer.write((f"HTTP/1.1 {code}\r\nContent-Type: {kind}; charset=utf-8\r\n"
                          f"Content-Length: {len(content)}\r\nCache-Control: no-store\r\n"
                          "Connection: close\r\n\r\n").encode() + content)
            await writer.drain()
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, OSError, ValueError):
            pass
        finally:
            writer.close()

    def respond(self, method, path, headers, body):
        def answer(code, data):
            return code, "application/json", json.dumps(data, ensure_ascii=False).encode()

        if method == "GET" and path == "/":
            return "200 OK", "text/html", PAGE.read_bytes()
        if method == "GET" and path == "/api/status":
            return answer("200 OK", self.status())
        if method != "POST":
            return answer("404 Not Found", {"error": "não encontrado"})
        # Só JSON: um formulário de outro site não consegue enviar esse tipo sem permissão.
        if not headers.get("content-type", "").startswith("application/json"):
            return answer("415 Unsupported Media Type", {"error": "envie JSON"})
        try:
            data = json.loads(body or b"{}")
            if path == "/api/config":
                self.config = validate(self.config, data)
                self.save()
                self.start_source()
                self.network_changed.set()
                return answer("200 OK", {"ok": True})
            if path == "/api/sim" and isinstance(self.source, SimSource):
                camera = int(data["camera"]) if "camera" in data else None
                self.source.command(data.get("action"), camera)
                return answer("200 OK", {"ok": True})
            if path == "/api/tallies/update":
                if not data.get("all") and not isinstance(data.get("id"), str):
                    raise ValueError("diga qual tally")
                confirmed = data.get("confirmed", [])
                if not isinstance(confirmed, list) or not all(isinstance(i, str) for i in confirmed):
                    raise ValueError("confirmação inválida")
                self.firmware.start(None if data.get("all") else data["id"], confirmed)
                return answer("200 OK", {"ok": True})
            if path == "/api/update/check" and self.updates:
                self.updates.check()  # só procura; instalar é na janela do hub
                return answer("200 OK", {"ok": True})
            if path == "/api/autostart" and self.startup:
                self.set_autostart(bool(data["enabled"]))
                return answer("200 OK", {"ok": True})
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
            return answer("400 Bad Request", {"error": str(error)})
        return answer("404 Not Found", {"error": "não encontrado"})


class Listener:
    """Atende os tallys na placa escolhida. Se o IP escolhido não existir agora, atende em todas."""

    def __init__(self, hub, host, port):
        self.hub, self.host, self.port = hub, host, port
        self.transport = None
        self.bound = None

    def wanted(self):
        chosen = self.hub.config["network"]
        if chosen and self.host == "0.0.0.0" and chosen in [a["ip"] for a in self.hub.adapters()]:
            return chosen
        return self.host

    async def open(self, address):
        loop = asyncio.get_running_loop()
        self.transport, _ = await loop.create_datagram_endpoint(lambda: self.hub.tallies,
                                                                sock=open_socket(address, self.port))
        self.bound = address
        self.hub.listening = "" if address == "0.0.0.0" else address

    async def update(self):
        address = self.wanted()
        if address == self.bound:
            return
        self.close()
        await asyncio.sleep(0.2)  # o Windows libera a porta logo depois
        self.hub.tallies.online.clear()  # quem estiver na rede escolhida se apresenta de novo
        try:
            await self.open(address)
        except OSError as error:
            log(f"não consegui usar a placa {address}: {error}")
            await self.open(self.host)
        log(f"atendendo os tallys em: {self.hub.listening or 'todas as placas'}")

    async def run(self):
        while True:
            self.hub.network_changed.clear()
            try:
                await self.update()
            except OSError as error:
                log(f"rede dos tallys indisponível: {error}")
                self.bound = None
            try:
                await asyncio.wait_for(self.hub.network_changed.wait(), 3)  # a placa pode aparecer depois
            except asyncio.TimeoutError:
                pass

    def close(self):
        if self.transport:
            self.transport.close()
            self.transport = None


async def serve(hub, host="0.0.0.0", udp_port=HUB_PORT, web_port=8080):
    """Liga o hub e fica rodando. Levanta OSError se uma porta já estiver em uso."""
    listener = Listener(hub, host, udp_port)
    await listener.open(host)  # porta ocupada aparece aqui
    watcher = None
    try:
        web_server = await asyncio.start_server(hub.handle_http, host, web_port)
        found = [a["ip"] for a in hub.adapters()] if host == "0.0.0.0" else [host]
        log(f"página do hub: http://{(found or ['127.0.0.1'])[0]}:{web_port}")
        if found[1:]:
            log(f"outras placas deste PC: {', '.join(found[1:])}")
        hub.start_source()
        watcher = asyncio.create_task(listener.run())
        async with web_server:
            await hub.publish_forever()
    finally:
        if watcher:
            watcher.cancel()
        if hub.firmware.task:
            hub.firmware.task.cancel()
        listener.close()

def add_arguments(parser):
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--udp-port", type=int, default=HUB_PORT)
    parser.add_argument("--web-port", type=int, default=8080)


def main():
    parser = argparse.ArgumentParser(description="Hub de tally para ATEM, vMix e OBS")
    add_arguments(parser)
    parser.add_argument("--config", default=str(Path(__file__).with_name("config.json")))
    args = parser.parse_args()
    try:
        asyncio.run(serve(Hub(args.config), args.host, args.udp_port, args.web_port))
    except KeyboardInterrupt:
        pass
    except OSError as error:
        log(f"não consegui abrir a porta: {error}. O hub (ou o simulador) já está rodando?")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
