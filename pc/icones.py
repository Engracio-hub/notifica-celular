"""Ícone real de cada app, pedido ao próprio Windows (o mesmo do menu Iniciar)."""
import ctypes
from ctypes import wintypes

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap

shell32, ole32, gdi32, user32 = (ctypes.windll.shell32, ctypes.windll.ole32,
                                 ctypes.windll.gdi32, ctypes.windll.user32)


class GUID(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD),
                ("d", ctypes.c_ubyte * 8)]


class BMIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("x", wintypes.LONG), ("y", wintypes.LONG), ("u", wintypes.DWORD), ("i", wintypes.DWORD)]


user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
gdi32.DeleteObject.argtypes = [wintypes.HBITMAP]


def do_windows(app_id: str, lado: int = 64) -> QPixmap | None:
    iid = GUID()
    ole32.CLSIDFromString("{bcc18b79-ba16-442f-80c4-8a59c30c463b}", ctypes.byref(iid))
    fabrica = ctypes.c_void_p()
    if shell32.SHCreateItemFromParsingName("shell:AppsFolder\\" + app_id, None,
                                           ctypes.byref(iid), ctypes.byref(fabrica)):
        return None
    vtab = ctypes.cast(fabrica, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    get_image = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.SIZE, ctypes.c_int,
                                   ctypes.POINTER(wintypes.HBITMAP))(vtab[3])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtab[2])
    bmp = wintypes.HBITMAP()
    erro = get_image(fabrica, wintypes.SIZE(lado, lado), 0x4, ctypes.byref(bmp))
    release(fabrica)
    if erro:
        return None
    info = BMIH(ctypes.sizeof(BMIH), lado, -lado, 1, 32, 0)
    buf = ctypes.create_string_buffer(lado * lado * 4)
    dc = user32.GetDC(None)
    linhas = gdi32.GetDIBits(dc, bmp, 0, lado, buf, ctypes.byref(info), 0)
    user32.ReleaseDC(None, dc)
    gdi32.DeleteObject(bmp)
    if not linhas:
        return None
    img = QImage(buf.raw, lado, lado, QImage.Format_ARGB32).copy()
    return QPixmap.fromImage(img)


def letra(nome: str, lado: int = 64) -> QPixmap:
    cores = ("#2563eb", "#7c3aed", "#db2777", "#dc2626", "#d97706", "#059669", "#0891b2")
    pm = QPixmap(lado, lado)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(cores[sum(map(ord, nome)) % len(cores)]))
    p.drawRoundedRect(0, 0, lado, lado, lado // 4, lado // 4)
    p.setPen(QColor("white"))
    f = QFont("Segoe UI")
    f.setPixelSize(lado // 2)
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, nome[:1].upper())
    p.end()
    return pm
