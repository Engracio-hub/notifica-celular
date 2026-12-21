"""Envio pela internet (ntfy.sh) para quando o celular está fora da rede de casa.

Para o app Notifica PC a mensagem vai cifrada com a chave do pareamento: o ntfy só vê ruído.
"""
import base64
import hashlib
import http.client
import json
import secrets
import socket
import threading
import time
import urllib.error
import urllib.request

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SERVIDOR = "https://ntfy.sh/"
ESPERA_REDE_LOCAL = 8  # segundos para o celular confirmar pela rede de casa
LIMITE = 4000  # o ntfy transforma em anexo o que passa de 4096 bytes


def topico(chave_hex: str) -> str:
    return "nc" + hashlib.sha256(b"topico" + bytes.fromhex(chave_hex)).hexdigest()[:32]


def novo_codigo() -> str:
    alfabeto = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alfabeto) for _ in range(6))


def parear_pela_internet(codigo: str, pareamento, parar: threading.Event, validade: float = 300) -> None:
    """Faz o mesmo pareamento da rede local, trocando as mensagens por um tópico do ntfy.

    O código só serve para os dois se encontrarem; quem garante a segurança continua sendo o
    número conferido nas duas telas e o clique em Permitir.
    """
    url = SERVIDOR + "ncp" + hashlib.sha256(b"parear" + codigo.encode()).hexdigest()[:32]
    fim, vistos = time.time() + validade, set()
    b64 = base64.b64decode

    def responder(dados: dict) -> None:
        corpo = "NCP:S:" + base64.b64encode(json.dumps(dados).encode()).decode()
        with urllib.request.urlopen(urllib.request.Request(
                url, data=corpo.encode(), headers={"User-Agent": "NotificaCelular"}), timeout=15) as r:
            r.read()

    def tratar(mensagem: str) -> None:
        d = json.loads(b64(mensagem[6:]))
        try:
            if d["passo"] == "parear1":
                p = pareamento.iniciar(b64(d["compromisso"]), str(d["nome"]))
                responder({"id": p["id"], "pc": socket.gethostname(),
                           "publica": base64.b64encode(p["publica"]).decode(),
                           "nonce": base64.b64encode(p["nonce"]).decode()})
            elif d["passo"] == "parear2":
                p = pareamento.revelar(d["id"], b64(d["publica"]), b64(d["nonce"]))

                def esperar():
                    p["decidido"].wait(max(0, p["expira"] - time.time()))
                    responder({"ok": "sim"} if p["aceito"] else {"erro": "recusado no PC"})

                threading.Thread(target=esperar, daemon=True).start()
        except PermissionError as e:
            responder({"erro": str(e)})

    while not parar.is_set() and time.time() < fim:
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    url + "/json?since=10m", headers={"User-Agent": "NotificaCelular"}), timeout=60) as r:
                for linha in r:
                    if parar.is_set() or time.time() >= fim:
                        return
                    m = json.loads(linha)
                    if m.get("event") == "message" and m["id"] not in vistos:
                        vistos.add(m["id"])
                        if m.get("message", "").startswith("NCP:C:"):
                            try:
                                tratar(m["message"])
                            except (ValueError, KeyError, TypeError):
                                pass  # lixo no tópico
        except (OSError, http.client.HTTPException, ValueError):
            time.sleep(3)


def cifrar(chave_hex: str, sessao: str, evento: dict) -> str:
    ev = dict(evento, titulo=evento["titulo"][:150])
    while True:
        claro = json.dumps({"sessao": sessao, "evento": ev}, ensure_ascii=False).encode()
        nonce = secrets.token_bytes(12)
        msg = "NC1:" + base64.b64encode(nonce + AESGCM(bytes.fromhex(chave_hex)).encrypt(nonce, claro, None)).decode()
        if len(msg) <= LIMITE or not ev["texto"]:
            return msg
        ev["texto"] = ev["texto"][:len(ev["texto"]) * 3 // 4]


def publicar(corpo: dict) -> None:
    pedido = urllib.request.Request(SERVIDOR, data=json.dumps(corpo).encode(),
                                    headers={"Content-Type": "application/json", "User-Agent": "NotificaCelular"})
    with urllib.request.urlopen(pedido, timeout=15) as r:
        r.read()


class Carteiro(threading.Thread):
    def __init__(self, cfg: dict, fila) -> None:
        super().__init__(daemon=True)
        self.cfg, self.fila = cfg, fila
        self.feito = 0
        self.enviadas = 0
        self.erro = ""

    def mandar(self, corpo: dict, ainda_vale=lambda: True) -> None:
        """Insiste enquanto for falha passageira (sem internet, limite); desiste se o ntfy recusar."""
        espera = 5
        while ainda_vale():
            try:
                publicar(corpo)
                self.enviadas += 1
                self.erro = ""
                return
            except urllib.error.HTTPError as e:
                if e.code != 429 and e.code < 500:
                    self.erro = f"ntfy recusou ({e.code})"
                    return
                self.erro = "limite do ntfy atingido" if e.code == 429 else f"ntfy fora do ar ({e.code})"
            except (OSError, http.client.HTTPException) as e:
                self.erro = f"sem internet ({type(e).__name__})"
            time.sleep(espera)
            espera = min(espera * 2, 300)

    def tratar(self, ev: dict) -> None:
        par = self.cfg.get("par")
        if not (self.cfg.get("internet") and par):
            return
        time.sleep(max(0, ev["hora"] + ESPERA_REDE_LOCAL - time.time()))
        self.mandar({"topic": topico(par["chave"]), "message": cifrar(par["chave"], self.fila.sessao, ev)},
                    lambda: (self.fila.confirmado < ev["id"] and self.cfg.get("par") is par
                             and bool(self.cfg.get("internet")) and time.time() - ev["hora"] < 43200))

    def run(self) -> None:
        while True:
            for ev in self.fila.depois_de(self.fila.sessao, self.feito, 30)["eventos"]:
                try:
                    self.tratar(ev)
                except Exception as e:  # um evento ruim não pode parar os próximos
                    self.erro = f"falha ao enviar ({type(e).__name__})"
                self.feito = ev["id"]
