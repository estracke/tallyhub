"""Procura versões novas do hub nas "releases" de um repositório público do GitHub.

Só baixa quando a pessoa manda, e só instala se o arquivo conferir com o SHA-256 informado pelo GitHub.
"""
import hashlib
import json
import re
import urllib.request
from pathlib import Path

VERSION = "1.0.0"
REPO = "estracke/tallyhub"  # repositório público só com o hub e o firmware
ASSET = "HubDeTally-Instalar.exe"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
MAX_BYTES = 200 * 1024 * 1024


def parse_version(text):
    """"v1.2.3" -> (1, 2, 3). None se não for um número de versão."""
    match = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", str(text).strip())
    return tuple(int(part) for part in match.groups()) if match else None


def open_url(url):
    request = urllib.request.Request(url, headers={"User-Agent": "HubDeTally", "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(request, timeout=20)


def check(current=VERSION, opener=open_url):
    """Devolve {"version", "url", "sha256"} se houver versão mais nova, senão None. Pode levantar OSError."""
    with opener(LATEST) as response:
        release = json.loads(response.read(1_000_000))
    found = parse_version(release.get("tag_name"))
    if not found or found <= parse_version(current):
        return None
    for asset in release.get("assets", []):
        url, digest = asset.get("browser_download_url", ""), asset.get("digest") or ""
        if asset.get("name") == ASSET and url.startswith(DOWNLOADS) and digest.startswith("sha256:"):
            return {"version": ".".join(map(str, found)), "url": url, "sha256": digest[7:].lower()}
    return None


def download(info, folder, opener=open_url):
    """Baixa o instalador e confere o conteúdo. Levanta OSError se não bater."""
    target = Path(folder) / ASSET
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
