"""Procura versões novas do hub nas "releases" de um repositório público do GitHub.

Cada versão leva junto um versao.json com o número e o SHA-256 do instalador. Ler esse arquivo não conta no
limite de 60 consultas por hora da API do GitHub, que é dividido por todos no mesmo endereço de internet.

Só baixa quando a pessoa manda, e só instala se o arquivo conferir com o SHA-256 informado pelo GitHub.
"""
import hashlib
import json
import re
import urllib.request
from pathlib import Path

VERSION = "1.4.0"
REPO = "estracke/tallyhub"  # repositório público só com o hub e o firmware
LATEST = f"https://github.com/{REPO}/releases/latest/download/versao.json"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
MAX_BYTES = 200 * 1024 * 1024


def installer_name(version):
    """Com a versão no nome, um download não grava por cima do anterior."""
    return f"HubDeTally-Instalar-{version}.exe"


def parse_version(text):
    """"v1.2.3" -> (1, 2, 3). None se não for um número de versão."""
    match = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", str(text).strip())
    return tuple(int(part) for part in match.groups()) if match else None


def open_url(url):
    request = urllib.request.Request(url, headers={"User-Agent": "HubDeTally"})
    return urllib.request.urlopen(request, timeout=20)


def check(current=VERSION, opener=open_url):
    """Devolve {"version", "url", "sha256"} se houver versão mais nova, senão None. Pode levantar OSError."""
    with opener(LATEST) as response:
        release = json.loads(response.read(10_000))
    found = parse_version(release.get("version"))
    digest = str(release.get("sha256", "")).lower()
    if not found or found <= parse_version(current) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return None
    version = ".".join(map(str, found))
    return {"version": version, "url": f"{DOWNLOADS}v{version}/{installer_name(version)}", "sha256": digest}

def download(info, folder, opener=open_url):
    """Baixa o instalador e confere o conteúdo. Levanta OSError se não bater."""
    target = Path(folder) / installer_name(info["version"])
    digest, size = hashlib.sha256(), 0
    with opener(info["url"]) as response, open(target, "wb") as out:
        while block := response.read(64 * 1024):
            size += len(block)
            if size > MAX_BYTES:
                break
            digest.update(block)
            out.write(block)
    if size > MAX_BYTES or digest.hexdigest() != info["sha256"]:
        target.unlink(missing_ok=True)
        raise OSError("o arquivo baixado não confere com o publicado")
    return target
