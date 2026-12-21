"""Cópias das notificações para Telegram, Discord, Gmail e WhatsApp. Tudo desligado por padrão.

Senhas e tokens são guardados cifrados pelo próprio Windows (DPAPI): só este usuário abre.
"""
import base64
import collections
import ctypes
import json
import smtplib
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes
from email.message import EmailMessage


class _Blob(ctypes.Structure):
    _fields_ = [("tam", wintypes.DWORD), ("dados", ctypes.POINTER(ctypes.c_char))]


def _dpapi(funcao: str, dados: bytes) -> bytes:
    buf = ctypes.create_string_buffer(dados, len(dados))
    entrada, saida = _Blob(len(dados), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    if not getattr(ctypes.windll.crypt32, funcao)(ctypes.byref(entrada), None, None, None, None, 0,
                                                 ctypes.byref(saida)):
        raise OSError("o Windows não conseguiu proteger/abrir o segredo")
    try:
        return ctypes.string_at(saida.dados, saida.tam)
    finally:
        ctypes.windll.kernel32.LocalFree(saida.dados)


def proteger(texto: str) -> str:
    return base64.b64encode(_dpapi("CryptProtectData", texto.encode())).decode()


def abrir(protegido: str) -> str:
    return _dpapi("CryptUnprotectData", base64.b64decode(protegido)).decode()


def _pedir(url: str, corpo: dict | None = None) -> bytes:
    pedido = urllib.request.Request(
        url, data=json.dumps(corpo).encode() if corpo is not None else None,
        headers={"Content-Type": "application/json", "User-Agent": "NotificaCelular (app pessoal, 1.0)"})
    with urllib.request.urlopen(pedido, timeout=20) as r:
        return r.read()


def telegram(c: dict, titulo: str, texto: str) -> None:
    _pedir(f"https://api.telegram.org/bot{abrir(c['token'])}/sendMessage",
           {"chat_id": c["chat"], "text": f"{titulo}\n{texto}"[:4000]})


def telegram_descobrir_chat(token: str) -> str:
    """Número da conversa de quem mandou a última mensagem ao bot."""
    r = json.loads(_pedir(f"https://api.telegram.org/bot{token}/getUpdates"))
    for item in reversed(r.get("result", [])):
        chat = item.get("message", {}).get("chat")
        if chat:
            return str(chat["id"])
    raise ValueError("Mande um \"oi\" para o seu bot no Telegram e clique de novo")


def discord(c: dict, titulo: str, texto: str) -> None:
    url = abrir(c["webhook"])
    if not url.startswith(("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")):
        raise ValueError("o endereço precisa começar com https://discord.com/api/webhooks/")
    # allowed_mentions vazio: um "@everyone" dentro de uma notificação não marca ninguém
    _pedir(url, {"content": f"**{titulo}**\n{texto}"[:1900], "allowed_mentions": {"parse": []}})


def gmail(c: dict, titulo: str, texto: str) -> None:
    m = EmailMessage()
    m["From"] = c["usuario"]
    m["To"] = c.get("destino") or c["usuario"]
    m["Subject"] = " ".join(titulo.split())[:150]
    m.set_content(texto or titulo)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(c["usuario"], abrir(c["senha"]).replace(" ", ""))
        s.send_message(m)


def whatsapp(c: dict, titulo: str, texto: str) -> None:
    q = urllib.parse.urlencode({"phone": c["telefone"], "text": f"*{titulo}*\n{texto}"[:900],
                                "apikey": abrir(c["apikey"])})
    resposta = _pedir("https://api.callmebot.com/whatsapp.php?" + q).decode("utf-8", "replace")
    if "apikey is invalid" in resposta.lower() or "error" in resposta.lower()[:400]:
        raise ValueError("o CallMeBot recusou: confira o número e a chave")


ENVIAR = {"telegram": telegram, "discord": discord, "gmail": gmail, "whatsapp": whatsapp}
# Notificação do próprio destino não volta para ele, senão vira um laço sem fim.
ECO = {"telegram": ("telegram",), "discord": ("discord",), "whatsapp": ("whatsapp",),
       "gmail": ("gmail", "mail", "outlook", "email", "e-mail")}


def explicar(e: Exception) -> str:
    """Motivo do erro sem repetir endereço, token ou senha."""
    if isinstance(e, urllib.error.HTTPError):
        return f"o serviço recusou (HTTP {e.code}). Confira os dados"
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return "o Gmail recusou a senha. Use uma Senha de app, não a senha normal"
    if isinstance(e, ValueError):
        return str(e)
    return f"falha de conexão ({type(e).__name__})"


class Repassador(threading.Thread):
    POR_MINUTO = 20

    def __init__(self, cfg: dict, fila) -> None:
        super().__init__(daemon=True)
        self.cfg, self.fila = cfg, fila
        self.feito = 0
        self.erros: dict[str, str] = {}
        self.recentes = collections.defaultdict(collections.deque)

    def tratar(self, ev: dict) -> None:
        for nome, c in list(self.cfg.get("canais", {}).items()):
            if not c.get("ligado") or nome not in ENVIAR:
                continue
            app = ev["app"].lower()
            if any(p in app or p in ev["titulo"].lower() for p in ECO[nome]):
                continue
            r, agora = self.recentes[nome], time.monotonic()
            while r and agora - r[0] > 60:
                r.popleft()
            if len(r) >= self.POR_MINUTO:
                self.erros[nome] = "muitas notificações de uma vez; algumas foram puladas"
                continue
            r.append(agora)
            try:
                ENVIAR[nome](c, f"{ev['app']}: {ev['titulo']}", ev["texto"])
                self.erros.pop(nome, None)
            except Exception as e:  # um destino com problema não derruba os outros
                self.erros[nome] = explicar(e)

    def run(self) -> None:
        while True:
            for ev in self.fila.depois_de(self.fila.sessao, self.feito, 30)["eventos"]:
                self.tratar(ev)
                self.feito = ev["id"]
