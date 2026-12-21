"""Leitura das notificações do Windows, filtro por app e servidor cifrado para o celular."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import sqlite3
import threading
import time
import winreg
import xml.etree.ElementTree as ET
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PORTA = 8765
BANCO = Path(os.environ["LOCALAPPDATA"]) / "Microsoft/Windows/Notifications/wpndatabase.db"
PASTA = Path(os.environ["APPDATA"]) / "NotificaCelular"
CONFIG = PASTA / "config.json"


def carregar_config() -> dict:
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    cfg.pop("codigo", None)  # pareamento antigo por código digitado não existe mais
    cfg.setdefault("par", None)  # chave do celular pareado
    cfg.setdefault("internet", True)  # fora de casa, cifrado
    cfg.pop("ntfy_app", None)  # o modo sem cifra (iPhone) foi removido
    cfg.pop("ntfy_topico", None)
    cfg.setdefault("apps", [])  # nenhum app marcado = nada é enviado
    salvar_config(cfg)
    return cfg


def salvar_config(cfg: dict) -> None:
    PASTA.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CONFIG)


def _sha(*partes: bytes) -> bytes:
    return hashlib.sha256(b"".join(partes)).digest()


class Pareamento:
    """Troca de chaves (ECDH) conferida por um número de 6 dígitos nas duas telas.

    O celular primeiro manda só o resumo (compromisso) da chave dele; assim quem estiver
    no meio da rede não consegue escolher chaves que gerem o mesmo número dos dois lados.
    """

    VALIDADE = 90

    def __init__(self) -> None:
        self.trava = threading.Lock()
        self.atual: dict | None = None
        self.pedidos: deque = deque()  # horários, para barrar tentativa em massa

    def iniciar(self, compromisso: bytes, nome: str) -> dict:
        with self.trava:
            if self.pendente():
                raise PermissionError("já há um pedido aguardando no PC")
            agora = time.time()
            while self.pedidos and agora - self.pedidos[0] > 600:
                self.pedidos.popleft()
            if len(self.pedidos) >= 6:
                raise PermissionError("muitas tentativas; espere 10 minutos")
            self.pedidos.append(agora)
            privada = ec.generate_private_key(ec.SECP256R1())
            publica = privada.public_key().public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
            self.atual = {"id": secrets.token_hex(8), "compromisso": compromisso, "nome": nome[:40],
                          "privada": privada, "publica": publica, "nonce": secrets.token_bytes(16),
                          "expira": time.time() + self.VALIDADE, "mostrar": False,
                          "decidido": threading.Event(), "aceito": False}
            return self.atual

    def revelar(self, ident: str, publica: bytes, nonce: bytes) -> dict:
        with self.trava:
            p = self.atual
            if not p or p["id"] != ident or p["mostrar"] or time.time() > p["expira"]:
                raise PermissionError("pedido desconhecido ou vencido")
            if not hmac.compare_digest(_sha(publica, nonce), p["compromisso"]):
                self.atual = None
                raise PermissionError("chave não confere com o compromisso")
            z = p["privada"].exchange(ec.ECDH(), serialization.load_der_public_key(publica))
            t = publica + p["publica"] + nonce + p["nonce"]
            p["numero"] = f"{int.from_bytes(_sha(b'sas', t)[:4], 'big') % 1_000_000:06d}"
            p["par"] = {"chave": _sha(b"chave", z, t).hex(), "token": _sha(b"token", z, t).hex(),
                        "nome": p["nome"]}
            p["mostrar"] = True
            return p

    def pendente(self) -> dict | None:
        p = self.atual
        if p and p["mostrar"] and not p["decidido"].is_set() and time.time() < p["expira"]:
            return p
        return None


def _conectar() -> sqlite3.Connection:
    return sqlite3.connect(BANCO.as_uri() + "?mode=ro", uri=True, timeout=2)


CHAVE_AJUSTES = r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings"


def apps_registrados() -> list[str]:
    """Apps que o Windows lista nos ajustes de notificação, mais os que têm toast guardado."""
    ids = {app for _, app, _ in ler_toasts()}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_AJUSTES) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                ids.add(winreg.EnumKey(k, i))
    except OSError:
        pass
    return [i for i in ids if i]


def ultimas_por_app() -> dict[str, float]:
    """Quando cada app notificou pela última vez (segundos desde 1970)."""
    con = _conectar()
    try:
        linhas = con.execute(
            "select h.PrimaryId, max(n.ArrivalTime) from Notification n "
            "join NotificationHandler h on h.RecordId = n.HandlerId "
            "where n.Type = 'toast' group by h.PrimaryId").fetchall()
    finally:
        con.close()
    return {app: hora / 10_000_000 - 11_644_473_600 for app, hora in linhas if hora}


def textos_do_toast(payload: bytes) -> list[str]:
    try:
        raiz = ET.fromstring(payload)
    except ET.ParseError:
        return []
    return [t.text.strip() for t in raiz.iter("text") if t.text and t.text.strip()]


def ler_toasts() -> list[tuple[int, str, bytes]]:
    """(ordem, app, xml) de todos os toasts que o Windows guarda agora."""
    con = _conectar()
    try:
        return con.execute(
            'select n."Order", h.PrimaryId, n.Payload from Notification n '
            "join NotificationHandler h on h.RecordId = n.HandlerId "
            "where n.Type = 'toast' order by n.\"Order\""
        ).fetchall()
    finally:
        con.close()


class Fila:
    def __init__(self) -> None:
        self.sessao = secrets.token_hex(8)  # muda a cada vez que o programa abre
        self.ultimo = 0
        self.confirmado = 0  # maior id que o celular já recebeu pela rede local
        self.eventos: deque = deque(maxlen=200)
        self.cond = threading.Condition()

    def publicar(self, app: str, titulo: str, texto: str) -> None:
        with self.cond:
            self.ultimo += 1
            self.eventos.append({"id": self.ultimo, "app": app, "titulo": titulo,
                                 "texto": texto, "hora": int(time.time())})
            self.cond.notify_all()

    def confirmar(self, sessao: str, desde: int) -> None:
        if sessao == self.sessao:
            self.confirmado = max(self.confirmado, min(desde, self.ultimo))

    def depois_de(self, sessao: str, desde: int, espera: float) -> dict:
        with self.cond:
            if sessao != self.sessao:
                desde = 0
            self.cond.wait_for(lambda: self.ultimo > desde, timeout=espera)
            return {"sessao": self.sessao, "ultimo": self.ultimo,
                    "eventos": [e for e in self.eventos if e["id"] > desde]}


class Vigia(threading.Thread):
    """Consulta o banco do Windows e publica só as notificações dos apps marcados."""

    def __init__(self, cfg: dict, fila: Fila, nome_de, intervalo: float = 2.0) -> None:
        super().__init__(daemon=True)
        self.cfg, self.fila, self.nome_de, self.intervalo = cfg, fila, nome_de, intervalo
        self.erro = ""
        self.vistos: set[int] | None = None

    def passo(self) -> None:
        linhas = ler_toasts()
        primeira = self.vistos is None  # o que já existia ao abrir não é reenviado
        vistos = self.vistos or set()
        for ordem, app, payload in linhas:
            if ordem in vistos or primeira or app not in self.cfg["apps"]:
                continue
            try:
                textos = textos_do_toast(payload)
                if textos:
                    self.fila.publicar(self.nome_de(app), textos[0], "\n".join(textos[1:]))
            except Exception as e:  # uma notificação estranha não para as outras
                self.erro = str(e)
        self.vistos = {linha[0] for linha in linhas}

    def run(self) -> None:
        while True:
            try:
                self.passo()
                self.erro = ""
            except Exception as e:
                self.erro = str(e)
            time.sleep(self.intervalo)


def criar_servidor(cfg: dict, fila: Fila, porta: int = PORTA, estado: dict | None = None,
                   host: str = "0.0.0.0", pareamento: Pareamento | None = None):
    estado = estado if estado is not None else {}
    pareamento = pareamento or Pareamento()
    situacoes: dict = {}

    def anotar(ip: str, situacao: str) -> None:
        """Diário curto (só endereço e resultado, nunca o conteúdo), para achar problema de conexão."""
        if situacoes.get(ip) != situacao:
            situacoes[ip] = situacao
            try:
                with open(CONFIG.with_name("conexoes.log"), "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%d/%m %H:%M:%S')} {ip} {situacao}\n")
            except OSError:
                pass

    contador = {"token": "", "ultimo": 0}
    trava_contador = threading.Lock()

    def autentico(par: dict, consulta: str, cabecalho: str) -> bool:
        """X-Auth = "n:HMAC(token, n|consulta)". n só cresce, então pedido copiado não vale de novo."""
        n, _, assinatura = cabecalho.partition(":")
        certa = hmac.new(par["token"].encode(), f"{n}|{consulta}".encode(), hashlib.sha256).hexdigest()
        if not n.isdigit() or not hmac.compare_digest(assinatura.encode("latin-1"), certa.encode()):
            return False
        with trava_contador:
            if contador["token"] != par["token"]:
                contador.update(token=par["token"], ultimo=0)
            if int(n) <= contador["ultimo"]:
                return False
            contador["ultimo"] = int(n)
        return True

    class Manipulador(BaseHTTPRequestHandler):
        timeout = 100

        def responder(self, corpo: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def do_POST(self):
            try:
                tamanho = int(self.headers.get("Content-Length", "0"))
                if not 0 < tamanho <= 4096:
                    raise ValueError("tamanho")
                d = json.loads(self.rfile.read(tamanho))
                b64 = base64.b64decode
                if self.path == "/parear1":
                    p = pareamento.iniciar(b64(d["compromisso"]), str(d["nome"]))
                    self.responder(json.dumps({
                        "id": p["id"], "pc": socket.gethostname(), "publica": base64.b64encode(p["publica"]).decode(),
                        "nonce": base64.b64encode(p["nonce"]).decode()}).encode())
                elif self.path == "/parear2":
                    p = pareamento.revelar(d["id"], b64(d["publica"]), b64(d["nonce"]))
                    p["decidido"].wait(max(0, p["expira"] - time.time()))
                    if not p["aceito"]:
                        raise PermissionError("recusado no PC")
                    self.responder(b"ok")
                else:
                    self.send_error(404)
            except PermissionError:
                self.send_error(403)
            except (ValueError, KeyError, TypeError):
                self.send_error(400)

        def do_GET(self):
            url = urlparse(self.path)
            par = cfg.get("par")
            if url.path != "/eventos" or not par or not autentico(par, url.query, self.headers.get("X-Auth", "")):
                anotar(self.client_address[0], "recusado: pareamento antigo ou inexistente"
                       if url.path == "/eventos" else f"pedido desconhecido {url.path[:40]}")
                estado["recusado"] = (self.client_address[0], time.time())
                time.sleep(1)
                self.send_error(403)
                return
            q = parse_qs(url.query)
            try:
                desde = int(q.get("desde", ["0"])[0])
                espera = min(float(q.get("espera", ["25"])[0]), 25.0)
            except ValueError:
                self.send_error(400)
                return
            anotar(self.client_address[0], "conectado")
            estado["celular"] = (self.client_address[0], time.time())
            fila.confirmar(q.get("sessao", [""])[0], desde)
            dados = fila.depois_de(q.get("sessao", [""])[0], desde, espera)
            if cfg.get("par") is not par:  # despareado enquanto esperava
                self.send_error(403)
                return
            nonce = secrets.token_bytes(12)
            cifrado = AESGCM(bytes.fromhex(par["chave"])).encrypt(nonce, json.dumps(dados).encode(), None)
            self.responder(base64.b64encode(nonce + cifrado))

        def log_message(self, *args):
            pass

    class Servidor(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False  # no Windows, True deixaria duas cópias na mesma porta

    return Servidor((host, porta), Manipulador)


def responder_buscas(porta: int = PORTA) -> None:
    """Responde ao "Procurar meu PC" do celular (difusão na rede local)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", porta))
    while True:
        try:
            dados, origem = s.recvfrom(64)
            if dados == b"NOTIFICA?":
                s.sendto(b"NOTIFICA!" + socket.gethostname().encode(), origem)
        except OSError:  # pacote estranho ou grande demais não derruba a busca
            pass


def ips_locais() -> list[str]:
    ips = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # não envia nada; só escolhe a interface
        ips.append(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
        if ip not in ips and not ip.startswith("127."):
            ips.append(ip)
    return ips
