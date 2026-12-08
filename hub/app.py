"""Hub de Tally para Windows: o mesmo hub de hub.py, com uma janela no lugar do terminal.

    HubDeTally.exe                 abre a janela
    HubDeTally.exe --minimizado    usado quando o Windows liga: fica só ao lado do relógio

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
import bandeja
import hub as core
from rede import log

TITLE = "Hub de Tally"
MUTEX = "HubDeTallyMutex"  # um hub aberto por vez
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "HubDeTally"
ICON = Path(__file__).with_name("tally.ico")
DATA = Path(os.environ.get("APPDATA") or Path.home()) / "HubDeTally"
CHECK_EVERY_MS = 60 * 60 * 1000  # o hub costuma ficar aberto por dias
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

    def __init__(self, args, updater):
        super().__init__(daemon=True)
        self.args, self.updater = args, updater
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
        self.hub.updates = self.updater  # a página mostra se há versão nova e pode mandar procurar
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

    def __init__(self):
        self.found = None     # {"version", "url", "sha256"}
        self.checked = None   # None = ainda não procurou; False = não conseguiu
        self.checking = False
        self.ready = None     # instalador já baixado e conferido
        self.error = None
        self.busy = False

    def status(self):
        return {"new": self.found["version"] if self.found else None, "checked": self.checked,
                "checking": self.checking}

    def check(self):
        if not self.checking:
            self.checking = True
            threading.Thread(target=self._check, daemon=True).start()

    def _check(self):
        try:
            found = atualiza.check()
            self.found, self.checked = found or self.found, True
        except (OSError, ValueError) as error:  # sem internet, por exemplo: tenta de novo mais tarde
            log(f"não consegui procurar atualização: {error}")
            self.checked = False
        finally:
            self.checking = False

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
    def __init__(self, root, engine, updater, tray, address):
        self.root, self.engine, self.updater, self.tray, self.address = root, engine, updater, tray, address
        self.error_shown = False
        self.open = True
        root.title(TITLE)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Unmap>", self.minimized)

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
        tk.Label(frame, text="Minimizar guarda o hub ao lado do relógio. Fechar desliga.", fg="#666").pack(anchor="w")

        line = tk.Frame(frame)
        line.pack(fill="x", pady=(8, 0))
        self.version = tk.Label(line, fg="#666")
        self.version.pack(side="left")
        tk.Button(line, text="Procurar atualização", command=updater.check).pack(side="right")
        self.update_button = tk.Button(frame, font=("Segoe UI", 10, "bold"), fg="white", bg="#2563eb", pady=4,
                                       command=self.ask_update)
        root.after(3000, self.look_for_update)
        self.refresh()
        self.read_tray()

    def look_for_update(self):
        """Só procura. Instalar é sempre pelo botão."""
        self.updater.check()
        self.root.after(CHECK_EVERY_MS, self.look_for_update)

    # ---- bandeja (ao lado do relógio) ----

    def minimized(self, event):
        if event.widget is self.root and self.tray:
            self.root.after(50, self.hide_if_minimized)

    def hide_if_minimized(self):
        if self.root.state() == "iconic":
            self.root.withdraw()

    def show(self):
        self.root.deiconify()
        self.root.attributes("-topmost", True)  # vem para a frente...
        self.root.attributes("-topmost", False)  # ...sem ficar presa lá
        self.root.focus_force()

    def read_tray(self):
        while self.tray and not self.tray.requests.empty():
            request = self.tray.requests.get()
            if request == "config":
                webbrowser.open(self.address)
                continue
            self.show()
            if request == "quit":
                self.close()
        if self.open:
            self.root.after(150, self.read_tray)

    # ---- atualização ----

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
        if updater.checking:
            state = "procurando..."
        elif updater.found:
            state = "há versão nova"
        else:
            state = {None: "", True: "em dia", False: "não consegui verificar"}[updater.checked]
        self.version.config(text=f"Versão {atualiza.VERSION}" + (f" · {state}" if state else ""))
        if updater.found:
            if updater.busy:
                self.update_button.config(text="Baixando...", state="disabled")
            else:
                label = f"Atualizar para {updater.found['version']}"
                self.update_button.config(text="Falhou. Tentar de novo" if updater.error else label, state="normal")
            if not self.update_button.winfo_manager():
                self.update_button.pack(fill="x", pady=(6, 0))

    def refresh(self):
        status = self.engine.status
        if self.engine.error:
            self.state.config(text="O hub não ligou", bg="#b00020")
            self.detail.config(text=f"{self.engine.error}\nVeja se outro hub já está aberto neste computador.")
            if not self.error_shown:  # mesmo que tenha começado escondido
                self.error_shown = True
                self.show()
        elif status:
            source = status["source"]
            summary = f"{source['name']}: {'funcionando' if source['ready'] else 'sem sinal'}"
            self.state.config(text=summary, bg="#1b5e20" if source["ready"] else "#8a6d00")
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
            if self.tray:
                self.tray.set_tip(f"{TITLE}\n{summary}\nTallys conectados: {len(found)}")
            if status["autostart"] is not None:
                self.autostart.set(status["autostart"])
                self.check.config(state="normal")
        self.show_update()
        self.root.after(700, self.refresh)

    def close(self):
        if self.engine.error or messagebox.askyesno(
                TITLE, "Fechar desliga o hub e os tallys param de acender.\n\nDesligar o hub?"):
            self.open = False
            self.root.destroy()


def already_open(mutex):
    """True se outro hub já está aberto neste computador."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    already_open.handle = kernel32.CreateMutexW(None, False, mutex)  # fica até o programa sair
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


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
    parser.add_argument("--nao-registrar", action="store_true", help="testes: não mexe no início do Windows nem no hub aberto")
    args = parser.parse_args()

    suffix = "Teste" if args.nao_registrar else ""  # a cópia de teste não se mistura com o hub em uso
    if already_open(MUTEX + suffix):
        if not args.minimizado:
            bandeja.show_running_hub(bandeja.CLASS_NAME + suffix)
        return
    DATA.mkdir(parents=True, exist_ok=True)
    if INSTALLED:
        open_log()

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # texto nítido em telas com zoom
    except (AttributeError, OSError):
        pass
    updater = Updater()
    engine = Engine(args, updater)
    engine.start()
    address = f"http://{'127.0.0.1' if args.host == '0.0.0.0' else args.host}:{args.web_port}"
    root = tk.Tk()
    try:
        root.iconbitmap(default=str(ICON))
    except tk.TclError:
        pass
    tray = bandeja.Tray(TITLE, ICON, bandeja.CLASS_NAME + suffix)
    if not tray.start_and_wait():
        log("sem ícone ao lado do relógio: a janela fica na barra de tarefas")
        tray = None
    Window(root, engine, updater, tray, address)
    if args.minimizado:
        root.withdraw() if tray else root.iconify()
    root.mainloop()
    if tray:
        tray.stop()


if __name__ == "__main__":
    main()
