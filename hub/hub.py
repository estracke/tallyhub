"""Hub de tally: uma conexão com o ATEM, vMix ou OBS e o estado repassado aos tallys pela rede.

    python hub/hub.py                         página em http://<ip-deste-pc>:8080
    python hub/app.py                         o mesmo, com janela (é o que o instalador usa)

Usa apenas a biblioteca padrão do Python.
"""
import argparse
import asyncio
import json
import socket
from pathlib import Path

from fontes import SOURCES, SimSource
from rede import HUB_PORT, Tallies, log, open_socket

PAGE = Path(__file__).with_name("pagina.html")
MAX_CAMERAS = 20
BEAT_SECONDS = 0.5

DEFAULTS = {
    "source": "sim",
    "autostart": True,  # abrir junto com o Windows (só vale no programa instalado)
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
        self.changed = asyncio.Event()
        self.seq = 0
        self.source = None
        self.task = None
        self.addresses = lambda: []  # IPs deste PC, para mostrar na página
        self.startup = None  # registra a abertura junto com o Windows; só existe no programa instalado
        self.update = None   # número da versão nova, quando a janela encontra uma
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
        if self.source.ready:
            message.update(air=self.source.air, t=self.states())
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
            "addresses": self.addresses(),
            "autostart": self.config["autostart"] if self.startup else None,
            "update": self.update,
            "tallies": self.tallies.listing(),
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
                return answer("200 OK", {"ok": True})
            if path == "/api/sim" and isinstance(self.source, SimSource):
                camera = int(data["camera"]) if "camera" in data else None
                self.source.command(data.get("action"), camera)
                return answer("200 OK", {"ok": True})
            if path == "/api/autostart" and self.startup:
                self.set_autostart(bool(data["enabled"]))
                return answer("200 OK", {"ok": True})
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
            return answer("400 Bad Request", {"error": str(error)})
        return answer("404 Not Found", {"error": "não encontrado"})


def lan_addresses():
    """IPs deste PC. O da rede principal (a do roteador) vem primeiro, antes de VPNs e placas virtuais."""
    found = sorted({i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # UDP: só escolhe a rota, não envia nada
            main = probe.getsockname()[0]
    except OSError:
        return found or ["127.0.0.1"]
    return [main] + [address for address in found if address != main]


async def serve(hub, host="0.0.0.0", udp_port=HUB_PORT, web_port=8080):
    """Liga o hub e fica rodando. Levanta OSError se uma porta já estiver em uso."""
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(lambda: hub.tallies, sock=open_socket(host, udp_port))
    try:
        web_server = await asyncio.start_server(hub.handle_http, host, web_port)
        hub.addresses = lan_addresses if host == "0.0.0.0" else lambda: [host]
        addresses = hub.addresses()
        log(f"página do hub: http://{addresses[0]}:{web_port}")
        if addresses[1:]:
            log(f"outras placas deste PC (VPN etc.): {', '.join(addresses[1:])}")
        hub.start_source()
        async with web_server:
            await hub.publish_forever()
    finally:
        transport.close()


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
