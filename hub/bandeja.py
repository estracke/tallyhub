"""Ícone ao lado do relógio do Windows, só com a biblioteca padrão.

Roda em uma linha de execução própria, com uma janela invisível que recebe os cliques. A janela do hub lê os
pedidos em 'requests': "show" (abrir a janela), "config" (abrir a configuração) e "quit" (desligar).
"""
import ctypes
import queue
import threading
from ctypes import wintypes

CLASS_NAME = "HubDeTallyBandeja"
WM_DESTROY, WM_CLOSE, WM_NULL, WM_TIMER = 0x0002, 0x0010, 0x0000, 0x0113
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
WM_TRAY = 0x8001  # clique no ícone
WM_SHOW = 0x8002  # outro hub foi aberto: mostrar esta janela
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MENU = ((1, "show", "Abrir o hub"), (2, "config", "Abrir configuração"), (3, "quit", "Desligar o hub"))

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class ICONDATA(ctypes.Structure):  # NOTIFYICONDATAW
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]


def _libraries():
    user32, shell32 = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32")
    kernel32 = ctypes.WinDLL("kernel32")

    def declare(library, name, result, *arguments):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments

    H, U, W, L = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    declare(kernel32, "GetModuleHandleW", wintypes.HMODULE, wintypes.LPCWSTR)
    declare(user32, "RegisterClassW", wintypes.ATOM, ctypes.POINTER(WNDCLASS))
    declare(user32, "CreateWindowExW", H, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, wintypes.HMENU, wintypes.HINSTANCE,
            wintypes.LPVOID)
    declare(user32, "DefWindowProcW", LRESULT, H, U, W, L)
    declare(user32, "DestroyWindow", wintypes.BOOL, H)
    declare(user32, "PostQuitMessage", None, ctypes.c_int)
    declare(user32, "PostMessageW", wintypes.BOOL, H, U, W, L)
    declare(user32, "GetMessageW", wintypes.BOOL, ctypes.POINTER(wintypes.MSG), H, U, U)
    declare(user32, "TranslateMessage", wintypes.BOOL, ctypes.POINTER(wintypes.MSG))
    declare(user32, "DispatchMessageW", LRESULT, ctypes.POINTER(wintypes.MSG))
    declare(user32, "RegisterWindowMessageW", U, wintypes.LPCWSTR)
    declare(user32, "SetTimer", W, H, W, U, wintypes.LPVOID)
    declare(user32, "KillTimer", wintypes.BOOL, H, W)
    declare(user32, "FindWindowW", H, wintypes.LPCWSTR, wintypes.LPCWSTR)
    declare(user32, "AllowSetForegroundWindow", wintypes.BOOL, wintypes.DWORD)
    declare(user32, "SetForegroundWindow", wintypes.BOOL, H)
    declare(user32, "GetCursorPos", wintypes.BOOL, ctypes.POINTER(wintypes.POINT))
    declare(user32, "CreatePopupMenu", wintypes.HMENU)
    declare(user32, "AppendMenuW", wintypes.BOOL, wintypes.HMENU, U, W, wintypes.LPCWSTR)
    declare(user32, "TrackPopupMenu", ctypes.c_int, wintypes.HMENU, U, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            H, wintypes.LPVOID)
    declare(user32, "DestroyMenu", wintypes.BOOL, wintypes.HMENU)
    declare(user32, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
    declare(user32, "LoadImageW", wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPCWSTR, U, ctypes.c_int,
            ctypes.c_int, U)
    declare(user32, "LoadIconW", wintypes.HICON, wintypes.HINSTANCE, wintypes.LPVOID)
    declare(shell32, "Shell_NotifyIconW", wintypes.BOOL, wintypes.DWORD, ctypes.POINTER(ICONDATA))
    return user32, shell32, kernel32


def show_running_hub(class_name=CLASS_NAME):
    """Pede ao hub que já está aberto para mostrar a janela. False se não achar."""
    user32 = _libraries()[0]
    window = user32.FindWindowW(class_name, None)
    if window:
        user32.AllowSetForegroundWindow(0xFFFFFFFF)
        user32.PostMessageW(window, WM_SHOW, 0, 0)
    return bool(window)


class Tray(threading.Thread):
    def __init__(self, tip, icon_path, class_name=CLASS_NAME):
        super().__init__(daemon=True)
        self.class_name = class_name
        self.requests = queue.SimpleQueue()
        self.tip, self.icon_path = tip, str(icon_path)
        self.window = None
        self.added = False
        self.ready = threading.Event()

    def start_and_wait(self):
        """True se dá para esconder a janela: há quem a traga de volta."""
        self.start()
        self.ready.wait(5)
        return bool(self.window)

    def run(self):
        try:
            self._run()
        finally:
            self.ready.set()

    def _run(self):
        user32, self.shell32, kernel32 = _libraries()
        self.user32 = user32
        instance = kernel32.GetModuleHandleW(None)
        self.taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")  # o Explorer reiniciou
        self.procedure = WNDPROC(self._message)  # guardado: o Windows chama enquanto a janela existir
        window_class = WNDCLASS(lpfnWndProc=self.procedure, hInstance=instance, lpszClassName=self.class_name)
        user32.RegisterClassW(ctypes.byref(window_class))
        window = user32.CreateWindowExW(0, self.class_name, self.class_name, 0, 0, 0, 0, 0, None, None, instance, None)
        if not window:
            return
        size = user32.GetSystemMetrics(49)  # SM_CXSMICON
        icon = (user32.LoadImageW(None, self.icon_path, 1, size, size, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
                or user32.LoadIconW(None, 32512))
        self.data = ICONDATA(cbSize=ctypes.sizeof(ICONDATA), hWnd=window, uID=1,
                             uFlags=NIF_MESSAGE | NIF_ICON | NIF_TIP, uCallbackMessage=WM_TRAY, hIcon=icon,
                             szTip=self.tip[:127])
        self.window = window
        self._add()
        self.ready.set()
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))

    def _add(self):
        self.added = bool(self.shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self.data)))
        if not self.added:  # ao ligar o Windows a barra pode não estar pronta: tenta de novo
            self.user32.SetTimer(self.window, 1, 3000, None)

    def _message(self, window, message, wparam, lparam):
        user32 = self.user32
        if message == WM_TRAY:
            if lparam == WM_LBUTTONUP:
                self.requests.put("show")
            elif lparam == WM_RBUTTONUP:
                self._menu()
        elif message == WM_SHOW:
            self.requests.put("show")
        elif message == WM_TIMER:
            user32.KillTimer(window, 1)
            self._add()
        elif message == self.taskbar_created:
            self._add()
        elif message == WM_CLOSE:
            self.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.data))
            user32.DestroyWindow(window)
        elif message == WM_DESTROY:
            user32.PostQuitMessage(0)
        else:
            return user32.DefWindowProcW(window, message, wparam, lparam)
        return 0

    def _menu(self):
        user32 = self.user32
        menu = user32.CreatePopupMenu()
        for number, _, text in MENU:
            user32.AppendMenuW(menu, 0, number, text)
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        user32.SetForegroundWindow(self.window)  # sem isso o menu não fecha ao clicar fora
        chosen = user32.TrackPopupMenu(menu, 0x0100 | 0x0002, point.x, point.y, 0, self.window, None)  # RETURNCMD
        user32.PostMessageW(self.window, WM_NULL, 0, 0)
        user32.DestroyMenu(menu)
        for number, request, _ in MENU:
            if number == chosen:
                self.requests.put(request)

    def set_tip(self, text):
        """Texto que aparece ao passar o mouse no ícone."""
        if self.window and text != self.tip:
            self.tip = text
            self.data.szTip = text[:127]
            if self.added:
                self.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self.data))

    def stop(self):
        if self.window:
            self.user32.PostMessageW(self.window, WM_CLOSE, 0, 0)
            self.join(2)
            self.window = None
