"""Atualiza o programa dos tallys pela rede.

O programa de cada placa vem junto com o hub (pasta firmware_bin, criada por montar-firmware.ps1).
Sem programa para a placa ou sem espaço, não envia. Câmera em uso, transmissão no ar ou sinal fraco são só
avisos: a página pede confirmação e quem decide é a pessoa.
Vai um tally por vez, e só passa ao próximo quando o anterior volta com a versão nova.
"""
import asyncio
import hashlib
import json
from pathlib import Path

from atualiza import parse_version
from rede import log

FOLDER = Path(__file__).with_name("firmware_bin")
TALLY_WEB_PORT = 80
MIN_RSSI = -75       # abaixo disso o envio tende a falhar no meio
SEND_SECONDS = 90
RETURN_SECONDS = 60  # tempo para o tally reiniciar e se apresentar de novo
FREE_SECONDS = 1.2   # tempo para o tally no programa receber que está livre, antes do envio
BOUNDARY = "----hubdetally"


def load_images(folder=FOLDER):
    """(versão, {placa: programa}). Sem a pasta, ("", {}): o hub funciona, só não atualiza tallys."""
    folder = Path(folder)
    try:
        index = json.loads((folder / "firmware.json").read_text(encoding="utf-8-sig"))
        if not parse_version(index["version"]):
            return "", {}
        return index["version"], {board: (folder / name).read_bytes() for board, name in index["boards"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "", {}


async def send_image(ip, port, image, local=""):
    """Envia o programa para o tally. Devolve (código HTTP, texto da resposta)."""
    head = (f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="firmware"; filename="firmware.bin"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n").encode()
    tail = f"\r\n--{BOUNDARY}--\r\n".encode()
    # O tally só grava se o tamanho e o MD5 conferirem, e só aceita o pedido com o cabeçalho do hub.
    request = (f"POST /update?size={len(image)}&md5={hashlib.md5(image).hexdigest()} HTTP/1.1\r\n"
               f"Host: {ip}\r\nX-Tally-Hub: 1\r\nContent-Type: multipart/form-data; boundary={BOUNDARY}\r\n"
               f"Content-Length: {len(head) + len(image) + len(tail)}\r\nConnection: close\r\n\r\n").encode()
    reader, writer = await asyncio.open_connection(ip, port, local_addr=(local, 0) if local else None)
    try:
        writer.write(request + head + image + tail)
        await writer.drain()
        lines = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")
        size = next((int(line.split(":", 1)[1]) for line in lines if line.lower().startswith("content-length:")), 0)
        body = await reader.readexactly(min(size, 500))
        return int(lines[0].split()[1]), body.decode("utf-8", "replace")
    finally:
        writer.close()


class TallyUpdates:
    def __init__(self, hub, folder=FOLDER, port=TALLY_WEB_PORT):
        self.hub, self.port = hub, port
        self.version, self.images = load_images(folder)
        self.return_seconds = RETURN_SECONDS
        self.free_seconds = FREE_SECONDS
        self.freed = None    # id do tally que, a pedido, recebe a própria câmera como livre durante o envio
        self.task = None
        self.progress = {}   # id -> (texto, deu errado?)
        self.current = None  # tally em atualização: continua na lista enquanto reinicia (ou se não voltar)

    @property
    def busy(self):
        return bool(self.task and not self.task.done())

    def available(self, tally):
        current = parse_version(tally["fw"])
        return bool(current and tally["board"] in self.images and current < parse_version(self.version))

    def blocked(self, tally):
        """Por que não dá para enviar. Vazio = dá."""
        if tally["free"] < len(self.images[tally["board"]]):
            return "falta espaço na memória da placa"
        return ""

    def warning(self, tally):
        """O que a pessoa precisa saber antes de confirmar. Vazio = nada."""
        source, found = self.hub.source, []
        state = self.hub.states().get(str(tally["cam"])) if source.ready else None
        if state == "pgm":
            found.append("a câmera está no programa (NO AR)")
        elif state == "pvw":
            found.append("a câmera está no preview")
        if source.ready and source.air:
            found.append("há transmissão no ar")
        if tally["rssi"] and tally["rssi"] < MIN_RSSI:
            found.append("o sinal de Wi-Fi está fraco e o envio pode falhar")
        return "; ".join(found)

    def note(self, tally):
        """Aviso para quem não tem como ser atualizado por aqui."""
        if not self.version:
            return ""
        if not tally["fw"]:
            return "programa antigo: grave uma vez pelo cabo"
        if tally["board"] not in self.images:
            return "não há programa para esta placa"
        return ""

    def listing(self):
        found = self.hub.tallies.listing()
        if self.current and all(t["id"] != self.current["id"] for t in found):
            found.append(dict(self.current, online=False))
        for tally in found:
            tally.setdefault("online", True)
            new = tally["online"] and self.available(tally)
            text, failed = self.progress.get(tally["id"], ("", False))
            tally.update(new=self.version if new else "", blocked=self.blocked(tally) if new else "",
                         warning=self.warning(tally) if new else "", note=self.note(tally), progress=text,
                         failed=failed)
        return sorted(found, key=lambda t: (t["cam"], t["id"]))

    def start(self, ident=None, confirmed=()):
        """Atualiza o tally pedido, ou todos os que têm versão nova.

        "confirmed" são os ids que a pessoa mandou atualizar mesmo com aviso. Quem ganhar um aviso depois fica
        para depois.
        """
        if self.busy:
            raise ValueError("já há uma atualização em andamento")
        queue = [t["id"] for t in self.hub.tallies.listing() if self.available(t) and ident in (None, t["id"])]
        if not queue:
            raise ValueError("nenhum tally conectado para atualizar")
        self.progress = {i: ("na fila", False) for i in queue}
        self.current = None
        self.task = asyncio.create_task(self.run(queue, frozenset(confirmed)))

    async def run(self, queue, confirmed):
        for position, ident in enumerate(queue):
            if not await self.update_one(ident, ident in confirmed):
                for other in queue[position + 1:]:
                    self.progress[other] = ("não enviado: parei no anterior", True)
                return

    def find(self, ident):
        return next((t for t in self.hub.tallies.listing() if t["id"] == ident), None)

    def say(self, ident, text, failed=False):
        self.progress[ident] = (text, failed)
        log(f"atualização do tally {ident}: {text}")

    async def send(self, tally, confirmed):
        """Envia o programa. Se o tally está no programa e a pessoa confirmou, antes avisa a ele que está livre,
        porque o próprio tally recusa atualização no ar."""
        on_air = confirmed and self.hub.source.ready and self.hub.states().get(str(tally["cam"])) == "pgm"
        try:
            if on_air:
                self.freed = tally["id"]
                for _ in range(2):  # duas vezes: um pacote pode se perder
                    self.hub.tallies.publish()
                    await asyncio.sleep(self.free_seconds / 2)
            return await asyncio.wait_for(
                send_image(tally["ip"], self.port, self.images[tally["board"]], self.hub.listening), SEND_SECONDS)
        finally:
            self.freed = None
            self.hub.changed.set()  # volta a mandar as cores de verdade

    async def update_one(self, ident, confirmed=False):
        """Devolve False quando algo deu errado e a fila deve parar."""
        tally = self.find(ident)
        if tally is None:
            self.say(ident, "não enviado: desconectou", True)
            return True
        if not self.available(tally):
            self.progress.pop(ident, None)
            return True
        # conferido na vez dele: o corte pode ter mudado
        reason = self.blocked(tally) or ("" if confirmed else self.warning(tally))
        if reason:
            self.say(ident, f"não enviado: {reason}", True)
            return True

        self.current = tally
        self.say(ident, "enviando…")
        try:
            code, text = await self.send(tally, confirmed)
        except (OSError, EOFError, ValueError, IndexError, asyncio.LimitOverrunError, asyncio.TimeoutError) as error:
            log(f"envio para {tally['ip']}: {error!r}")
            self.say(ident, "o envio falhou. Confira este tally", True)
            return False
        if code == 409:  # o próprio tally recusou e continua como estava
            self.say(ident, f"o tally recusou: {text}", True)
            self.current = None
            return True
        if code != 200:
            self.say(ident, f"resposta inesperada ({code}). Confira este tally", True)
            return False

        self.say(ident, "reiniciando…")
        loop = asyncio.get_running_loop()
        limit = loop.time() + self.return_seconds
        while loop.time() < limit:
            back = self.find(ident)
            if back and back["fw"] == self.version:
                self.say(ident, "atualizado")
                self.current = None
                return True
            await asyncio.sleep(0.2)
        self.say(ident, "não voltou com a versão nova. Confira este tally", True)
        return False
