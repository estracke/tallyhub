"""Hub de Tally para Windows: o mesmo hub de hub.py, com uma janela no lugar do terminal.

    HubDeTally.exe                 abre a janela
    HubDeTally.exe --minimizado    usado quando o Windows liga

A configuração e o registro ficam em %APPDATA%\\HubDeTally.
"""
import argparse
import asyncio
import ctypes
import os
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
import winreg
from pathlib import Path
from tkinter import messagebox

import atualiza
import hub as core
from rede import log

TITLE = "Hub de Tally"
MUTEX = "HubDeTallyMutex"  # um hub aberto por vez
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "HubDeTally"
DATA = Path(os.environ.get("APPDATA") or Path.home()) / "HubDeTally"
CHECK_EVERY_MS = 6 * 60 * 60 * 1000  # o hub costuma ficar aberto por dias
INSTALLED = getattr(sys, "frozen", False)


def register_startup(enabled):
    """Liga ou desliga a abertura junto com o Windows, para o usuário atual."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, f'"{sys.executable}" --minimizado')
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


class Engine(threading.Thread):
    """Roda o hub em segundo plano e deixa uma cópia do estado para a janela."""

    def __init__(self, args):
        super().__init__(daemon=True)
        self.args = args
        self.hub = self.loop = self.status = self.error = None

    def run(self):
        try:
            asyncio.run(self.main())
        except Exception as error:  # a janela mostra; sem isso o hub pararia calado
            log(f"o hub parou: {error!r}")
            self.error = str(error)

    async def main(self):
        self.loop = asyncio.get_running_loop()
        self.hub = core.Hub(self.args.config)
        if INSTALLED and not self.args.nao_registrar:
            self.hub.startup = register_startup
            register_startup(self.hub.config["autostart"])
        server = asyncio.create_task(core.serve(self.hub, self.args.host, self.args.udp_port, self.args.web_port))
        while not server.done():
            if self.hub.source:
                self.status = self.hub.status()
            await asyncio.sleep(0.5)
        server.result()

    def set_autostart(self, enabled):
        self.loop.call_soon_threadsafe(self.hub.set_autostart, enabled)


class Updater:
    """Procura e instala versões novas sem travar a janela nem o hub."""

    def __init__(self, engine):
        self.engine = engine
        self.found = None   # {"version", "url", "sha256"}
        self.ready = None   # instalador já baixado e conferido
        self.error = None
        self.busy = False

    def check(self):
        threading.Thread(target=self._check, daemon=True).start()

    def _check(self):
        try:
            found = atualiza.check()
        except (OSError, ValueError) as error:  # sem internet, por exemplo: tenta de novo mais tarde
            log(f"não consegui procurar atualização: {error}")
            return
        if found:
            self.found = found
            if self.engine.hub:
                self.engine.hub.update = found["version"]

    def download(self):
        self.busy, self.error = True, None
        threading.Thread(target=self._download, daemon=True).start()

    def _download(self):
        try:
            self.ready = atualiza.download(self.found, tempfile.mkdtemp(prefix="hubtally-"))
        except (OSError, ValueError) as error:
            log(f"atualização falhou: {error}")
            self.error = str(error)
        self.busy = False


class Window:
    def __init__(self, root, engine, address):
        self.root, self.engine, self.address = root, engine, address
        root.title(TITLE)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)

        frame = tk.Frame(root, padx=18, pady=14)
        frame.pack()
        self.state = tk.Label(frame, text="Ligando...", font=("Segoe UI", 15, "bold"), fg="white", bg="#555",
                              width=28, pady=10)
        self.state.pack(fill="x")
        self.detail = tk.Label(frame, wraplength=360, justify="center", pady=6)
        self.detail.pack()
        self.tallies = tk.Label(frame, justify="left", pady=4)
        self.tallies.pack()
        tk.Button(frame, text="Abrir configuração", font=("Segoe UI", 11, "bold"), pady=6,
                  command=lambda: webbrowser.open(address)).pack(fill="x", pady=(6, 4))
        self.autostart = tk.BooleanVar(value=True)
        self.check = tk.Checkbutton(frame, text="Abrir quando o Windows ligar", variable=self.autostart,
                                    command=lambda: engine.set_autostart(self.autostart.get()), state="disabled")
        self.check.pack(anchor="w")
        tk.Label(frame, text="Minimizar deixa o hub funcionando. Fechar desliga.", fg="#666").pack(anchor="w")
        tk.Label(frame, text=f"Versão {atualiza.VERSION}", fg="#999").pack(anchor="e")
        self.updater = Updater(engine)
        self.update_button = tk.Button(frame, font=("Segoe UI", 10, "bold"), fg="white", bg="#2563eb", pady=4,
                                       command=self.ask_update)
        root.after(3000, self.look_for_update)
        self.refresh()

    def look_for_update(self):
        """Só procura. Instalar é sempre pelo botão."""
        self.updater.check()
        self.root.after(CHECK_EVERY_MS, self.look_for_update)

    def ask_update(self):
        if messagebox.askyesno(TITLE, f"Baixar e instalar a versão {self.updater.found['version']}?\n\n"
                                      "O hub fecha por alguns segundos. Não atualize durante uma transmissão."):
            self.updater.download()

    def show_update(self):
        updater = self.updater
        if updater.ready:
            installer, updater.ready = updater.ready, None
            try:
                # O próprio instalador fecha este hub, e só depois que a permissão do Windows for dada.
                os.startfile(installer, arguments="/SILENT")
            except OSError as error:
                updater.error = str(error)
        if updater.found:
            if updater.busy:
                self.update_button.config(text="Baixando...", state="disabled")
            else:
                label = f"Atualizar para {updater.found['version']}"
                self.update_button.config(text="Falhou. Tentar de novo" if updater.error else label, state="normal")
            if not self.update_button.winfo_ismapped():
                self.update_button.pack(fill="x", pady=(6, 0))

    def refresh(self):
        status = self.engine.status
        if self.engine.error:
            self.state.config(text="O hub não ligou", bg="#b00020")
            self.detail.config(text=f"{self.engine.error}\nVeja se outro hub já está aberto neste computador.")
        elif status:
            source = status["source"]
            self.state.config(text=f"{source['name']}: {'funcionando' if source['ready'] else 'sem sinal'}",
                              bg="#1b5e20" if source["ready"] else "#8a6d00")
            self.detail.config(text="" if source["ready"] else source["detail"])
            found = status["tallies"]
            lines = [f"Câmera {t['cam']}: {t['name'] or t['id']}" for t in found[:12]]
            if len(found) > 12:
                lines.append(f"e mais {len(found) - 12}")
            waiting = sum(1 for t in found if t["new"])
            if waiting:
                lines.append(f"Com atualização: {waiting} (use Abrir configuração)")
            network = status["listening"] or "todas as placas"
            self.tallies.config(text="\n".join([f"Rede dos tallys: {network}", f"Tallys conectados: {len(found)}"]
                                                + lines))
            if status["autostart"] is not None:
                self.autostart.set(status["autostart"])
                self.check.config(state="normal")
        self.show_update()
        self.root.after(700, self.refresh)

    def close(self):
        if self.engine.error or messagebox.askyesno(
                TITLE, "Fechar desliga o hub e os tallys param de acender.\n\nDesligar o hub?"):
            self.root.destroy()


def already_open():
    """True se outro hub já está aberto. Nesse caso, traz a janela dele para a frente."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    already_open.handle = kernel32.CreateMutexW(None, False, MUTEX)  # fica até o programa sair
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def show_other_window():
    user32 = ctypes.WinDLL("user32")
    window = user32.FindWindowW("TkTopLevel", TITLE)
    if window:
        user32.ShowWindow(window, 9)  # SW_RESTORE
        user32.SetForegroundWindow(window)


def open_log():
    """Sem terminal, o registro vai para um arquivo."""
    path = DATA / "hub.log"
    if path.exists() and path.stat().st_size > 1_000_000:
        path.replace(DATA / "hub.antigo.log")
    sys.stdout = sys.stderr = open(path, "a", encoding="utf-8", buffering=1)


def main():
    parser = argparse.ArgumentParser(description="Hub de Tally")
    core.add_arguments(parser)
    parser.add_argument("--config", default=str(DATA / "config.json"))
    parser.add_argument("--minimizado", action="store_true")
    parser.add_argument("--nao-registrar", action="store_true", help="não mexer no início do Windows (testes)")
    args = parser.parse_args()

    if already_open():
        if not args.minimizado:
            show_other_window()
        return
    DATA.mkdir(parents=True, exist_ok=True)
    if INSTALLED:
        open_log()
    first_time = not Path(args.config).exists()

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # texto nítido em telas com zoom
    except (AttributeError, OSError):
        pass
    engine = Engine(args)
    engine.start()
    address = f"http://{'127.0.0.1' if args.host == '0.0.0.0' else args.host}:{args.web_port}"
    root = tk.Tk()
    Window(root, engine, address)
    if args.minimizado:
        root.iconify()
    elif first_time:
        root.after(1500, lambda: webbrowser.open(address))
    root.mainloop()


if __name__ == "__main__":
    main()
