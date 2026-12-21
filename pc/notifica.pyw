"""Janela e ícone da bandeja: parear o celular e escolher quais apps vão para ele."""
import html
import json
import re
import subprocess
import sys
import threading
import time
import unicodedata
import winreg

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QStyle, QStyledItemDelegate, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

import canais
import destinos
import fora
import icones
import nucleo

# Cores do sistema no padrão das diretrizes da Apple (claro e escuro).
CLARO = dict(fundo="#f2f2f7", card="#ffffff", separador="#d9d9de", texto="#1c1c1e", suave="#6e6e73",
             marca="#007aff", sobre="#ececf1", ok="#34c759", trilho="#e3e3e8", campo="#e3e3e9",
             segmento="#ffffff", perigo="#ff3b30")
ESCURO = dict(fundo="#000000", card="#1c1c1e", separador="#38383a", texto="#ffffff", suave="#98989f",
              marca="#0a84ff", sobre="#2c2c2e", ok="#30d158", trilho="#39393d", campo="#1c1c1e",
              segmento="#636366", perigo="#ff453a")
COR = dict(CLARO)

QSS = """
QWidget {{ background: {fundo}; color: {texto}; font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 10pt; }}
QLabel, QCheckBox {{ background: transparent; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {suave}; border-radius: 4px; }}
QCheckBox::indicator:checked {{ background: {marca}; border-color: {marca}; }}
QFrame#card {{ background: {card}; border: none; border-radius: 14px; }}
QFrame#fio {{ background: {separador}; border: none; max-height: 1px; min-height: 1px; }}
QFrame#segmentado {{ background: {trilho}; border-radius: 10px; }}
QLabel#titulo {{ font-family: 'Segoe UI Variable Display', 'Segoe UI'; font-size: 22pt; font-weight: 700; }}
QLabel#secao {{ color: {suave}; font-size: 9pt; font-weight: 600; padding-left: 14px; }}
QLabel#forte {{ font-size: 12pt; font-weight: 600; }}
QLabel#suave, QCheckBox {{ color: {suave}; }}
QLineEdit {{ background: {campo}; border: 2px solid transparent; border-radius: 10px; padding: 7px 10px; }}
QLineEdit:focus {{ border-color: {marca}; }}
QPushButton {{ background: {trilho}; border: none; border-radius: 9px; padding: 8px 16px; font-weight: 600; }}
QPushButton:hover {{ background: {sobre}; }}
QPushButton#principal {{ background: {marca}; color: white; }}
QPushButton#texto {{ background: transparent; color: {marca}; padding: 6px 4px; }}
QPushButton#perigo {{ background: transparent; color: {perigo}; padding: 6px 4px; }}
QPushButton#linha {{ background: transparent; text-align: left; padding: 9px 0; font-weight: 400; }}
QPushButton#linha:hover {{ color: {marca}; }}
QPushButton#segmento {{ background: transparent; border-radius: 8px; padding: 5px 16px; font-weight: 500; }}
QPushButton#segmento:checked {{ background: {segmento}; font-weight: 600; }}
QListWidget {{ background: {card}; border: none; border-radius: 14px; padding: 4px 0; outline: 0; }}
QTabWidget::pane {{ background: {card}; border: none; border-radius: 12px; top: 6px; }}
QTabWidget QWidget QLabel {{ background: transparent; }}
QTabBar::tab {{ background: {trilho}; padding: 6px 18px; color: {texto}; }}
QTabBar::tab:first {{ border-top-left-radius: 8px; border-bottom-left-radius: 8px; }}
QTabBar::tab:last {{ border-top-right-radius: 8px; border-bottom-right-radius: 8px; }}
QTabBar::tab:selected {{ background: {marca}; color: white; }}
QScrollBar:vertical {{ background: transparent; width: 7px; margin: 6px 2px; }}
QScrollBar::handle:vertical {{ background: {separador}; border-radius: 2px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
"""


def pintar_chave(p: QPainter, r: QRect, ligado: bool) -> None:
    """Chave liga/desliga no formato do iOS."""
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(COR["ok"] if ligado else COR["trilho"]))
    p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
    d = r.height() - 4
    x = r.right() - d - 1 if ligado else r.x() + 2
    p.setBrush(QColor(0, 0, 0, 40))
    p.drawEllipse(x, r.y() + 3, d, d)
    p.setBrush(QColor("white"))
    p.drawEllipse(x, r.y() + 2, d, d)


class Chave(QAbstractButton):
    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(46, 28)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pintar_chave(p, self.rect(), self.isChecked())


def nomes_do_menu_iniciar() -> dict:
    try:
        saida = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        return {a["AppID"]: a["Name"] for a in json.loads(saida.decode("utf-8", "replace"))}
    except (OSError, ValueError, subprocess.SubprocessError, TypeError, KeyError):
        return {}


MENU_INICIAR: dict = {}

# Ids técnicos conhecidos -> nome que a pessoa reconhece.
APELIDOS = {
    "com.squirrel.whatsapp.whatsapp": "WhatsApp (antigo)",
    "windows.defender.securitycenter": "Segurança do Windows",
    "windows.systemtoast.securityandmaintenance": "Segurança e manutenção",
    "windows.systemtoast.lowdisk": "Pouco espaço em disco",
    "windows.systemtoast.startupapp": "Apps na inicialização",
    "microsoft.yourphone_8wekyb3d8bbwe!yourphonedevicestatus": "Vincular ao Celular (status)",
    "microsoft.powertoyswin32": "PowerToys",
}


def nome_conhecido(app_id: str) -> str | None:
    """Nome amigável de verdade, ou None se o Windows só tem um identificador técnico."""
    if app_id.lower() in APELIDOS:
        return APELIDOS[app_id.lower()]
    if MENU_INICIAR.get(app_id):
        return MENU_INICIAR[app_id]
    for raiz in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(raiz, "Software\\Classes\\AppUserModelId\\" + app_id) as k:
                nome = winreg.QueryValueEx(k, "DisplayName")[0]
                if nome and not nome.startswith("@"):
                    return nome
        except OSError:
            pass
    if "!http" in app_id:  # notificação de site dentro do navegador
        base, _, url = app_id.partition("!")
        navegador = "Edge" if "Edge" in base else nome_de(base)
        site = url.split("//")[-1].strip("/").removeprefix("www.")
        return f"{site} ({navegador})"
    return None


def nome_de(app_id: str) -> str:
    nome = nome_conhecido(app_id)
    if nome:
        return nome
    curto = app_id.replace("/", "\\").rstrip("\\").split("\\")[-1]
    if "!" in curto:
        pacote, _, curto = curto.partition("!")
        if curto == "App":
            curto = pacote.split("_")[0]
    curto = re.sub(r"(?i)\.exe$|\{.*\}", "", curto).strip(". ")
    partes = [p for p in curto.split(".") if p]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", partes[-1]) if partes else app_id


def sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(c))


def quando(hora: float) -> str:
    d, agora = time.localtime(hora), time.localtime()
    if d[:3] == agora[:3]:
        return time.strftime("hoje às %H:%M", d)
    return time.strftime("em %d/%m", d)


def icone() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#2563eb"))
    p.drawRoundedRect(2, 2, 60, 60, 16, 16)
    p.setBrush(QColor("white"))
    p.drawRoundedRect(20, 10, 24, 44, 6, 6)
    p.setBrush(QColor("#f59e0b"))
    p.drawEllipse(36, 6, 20, 20)
    p.end()
    return QIcon(pm)


class Linha(QStyledItemDelegate):
    """Linha de lista agrupada: ícone, nome, última notificação, chave e fio separador."""

    def sizeHint(self, opcao, indice):
        return QSize(100, 58)

    def paint(self, p: QPainter, op, indice):
        d = indice.data(Qt.UserRole)
        r = op.rect
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if op.state & QStyle.State_MouseOver:
            p.fillRect(r, QColor(COR["sobre"]))
        p.drawPixmap(QRect(r.x() + 16, r.y() + 13, 32, 32), d["icone"])
        x, larg = r.x() + 62, r.width() - 62 - 76
        p.setFont(QFont("Segoe UI Variable Text", 10))
        p.setPen(QColor(COR["texto"]))
        nome = p.fontMetrics().elidedText(d["nome"], Qt.ElideRight, larg)
        p.drawText(QRect(x, r.y() + 8, larg, 22), Qt.AlignVCenter, nome)
        p.setFont(QFont("Segoe UI Variable Text", 8))
        p.setPen(QColor(COR["suave"]))
        p.drawText(QRect(x, r.y() + 30, larg, 18), Qt.AlignVCenter, d["sub"])
        pintar_chave(p, QRect(r.right() - 60, r.y() + 16, 44, 26), d["marcado"])
        if indice.row() < indice.model().rowCount() - 1:
            p.setPen(QColor(COR["separador"]))
            p.drawLine(x, r.bottom(), r.right(), r.bottom())
        p.restore()


class Janela(QWidget):
    def __init__(self, cfg, fila, vigia, estado, pareamento, carteiro, repassador):
        super().__init__()
        self.cfg, self.fila, self.vigia, self.estado = cfg, fila, vigia, estado
        self.pareamento, self.carteiro, self.repassador = pareamento, carteiro, repassador
        self.apps: list[dict] = []
        self.icones: dict = {}
        self.perguntando = False
        self.codigo = ""
        self.setWindowTitle("Notifica Celular")
        self.setWindowIcon(icone())
        self.resize(480, 760)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 14, 20, 14)
        v.setSpacing(8)

        v.addWidget(QLabel("Notificações", objectName="titulo"))

        def cartao():
            card = QFrame(objectName="card")
            c = QVBoxLayout(card)
            c.setContentsMargins(16, 12, 16, 12)
            c.setSpacing(4)
            v.addWidget(card)
            return c

        def fio(c):
            c.addWidget(QFrame(objectName="fio"))

        c = cartao()
        self.status = QLabel(objectName="forte")
        self.detalhe = QLabel(objectName="suave", wordWrap=True,
                              textInteractionFlags=Qt.TextSelectableByMouse)
        c.addWidget(self.status)
        c.addWidget(self.detalhe)
        h = QHBoxLayout()
        h.setSpacing(14)
        self.b_teste = QPushButton("Enviar teste", objectName="texto")
        self.b_teste.clicked.connect(self.teste)
        self.b_desparear = QPushButton("Desparear", objectName="perigo")
        self.b_desparear.clicked.connect(self.desparear)
        h.addWidget(self.b_teste)
        h.addStretch()
        h.addWidget(self.b_desparear)
        c.addLayout(h)

        v.addSpacing(8)
        v.addWidget(QLabel("ENVIO", objectName="secao"))
        c = cartao()
        h = QHBoxLayout()
        h.addWidget(QLabel("Funcionar fora de casa"))
        h.addStretch()
        self.c_internet = Chave()
        self.c_internet.setChecked(cfg.get("internet", True))
        self.c_internet.toggled.connect(self.internet)
        h.addWidget(self.c_internet)
        c.addLayout(h)
        fio(c)
        b = QPushButton("Telegram, Discord, Gmail e WhatsApp   ›", objectName="linha")
        b.clicked.connect(lambda: self.outros_destinos())
        c.addWidget(b)
        fio(c)
        self.b_internet = QPushButton(objectName="linha")
        self.b_internet.clicked.connect(self.parear_internet)
        c.addWidget(self.b_internet)

        v.addSpacing(8)
        v.addWidget(QLabel("APPS", objectName="secao"))
        h = QHBoxLayout()
        self.busca = QLineEdit(placeholderText="Buscar", clearButtonEnabled=True)
        self.busca.textChanged.connect(self.desenhar)
        h.addWidget(self.busca, 1)
        segmentado = QFrame(objectName="segmentado")
        hs = QHBoxLayout(segmentado)
        hs.setContentsMargins(2, 2, 2, 2)
        hs.setSpacing(0)
        self.f_todos = QPushButton("Todos", objectName="segmento", checkable=True, checked=True)
        self.f_marcados = QPushButton("Enviando", objectName="segmento", checkable=True)
        grupo = QButtonGroup(self)
        for botao in (self.f_todos, self.f_marcados):
            grupo.addButton(botao)
            hs.addWidget(botao)
            botao.clicked.connect(self.desenhar)
        h.addWidget(segmentado)
        v.addLayout(h)

        self.lista = QListWidget()
        self.lista.setItemDelegate(Linha(self.lista))
        self.lista.setMouseTracking(True)
        self.lista.setSelectionMode(QListWidget.NoSelection)
        self.lista.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.lista.itemClicked.connect(self.alternar)
        v.addWidget(self.lista, 1)

        h = QHBoxLayout()
        self.sistema = QCheckBox("Mostrar itens do sistema")
        self.sistema.toggled.connect(self.desenhar)
        h.addWidget(self.sistema)
        h.addStretch()
        atualizar = QPushButton("Atualizar lista", objectName="texto")
        atualizar.clicked.connect(self.recarregar)
        h.addWidget(atualizar)
        v.addLayout(h)

        self.recarregar()
        t = QTimer(self)
        t.timeout.connect(self.tique)
        t.start(700)
        self.tique()

    def tique(self):
        pedido = self.pareamento.pendente()
        if pedido and not self.perguntando:
            self.perguntar(pedido)
        par, celular = self.cfg["par"], self.estado.get("celular")
        ligado = bool(par and celular and time.time() - celular[1] < 40)
        ips = nucleo.ips_locais()
        ip = ips[0] if ips else "sem rede"
        if not par:
            status, cor = "Nenhum celular pareado", COR["suave"]
            detalhe = f"No celular, abra o Notifica PC e toque em Procurar meu PC.\nSe não aparecer, o IP é {ip}"
        else:
            status = f"{par['nome']} " + ("conectado" if ligado else "desconectado")
            cor = COR["ok"] if ligado else COR["suave"]
            detalhe = f"IP deste PC: {ip}  ·  enviadas nesta sessão: {self.fila.ultimo}"
        if self.carteiro.enviadas:
            detalhe += f"\nPela internet: {self.carteiro.enviadas}"
        if self.carteiro.erro:
            detalhe += f"\nInternet: {self.carteiro.erro}"
        if self.codigo and time.time() > self.codigo_ate:
            self.cancelar_internet()
        self.b_internet.setText("Cancelar pareamento pela internet" if self.codigo
                                else "Parear celular pela internet   ›")
        if self.codigo:
            detalhe += (f"\nNo celular, toque em Parear pela internet e digite  "
                        f"{self.codigo[:3]} {self.codigo[3:]}  (vale 5 minutos)")
        recusado = self.estado.get("recusado")
        if recusado and time.time() - recusado[1] < 60:
            detalhe += (f"\nUm aparelho ({recusado[0]}) está tentando com pareamento antigo. "
                        "Nele, instale o APK novo e toque em Procurar meu PC.")
        for nome, erro in list(self.repassador.erros.items()):
            detalhe += f"\n{destinos.FICHAS[nome][0]}: {erro}"
        if self.vigia.erro:
            detalhe += f"\nErro ao ler notificações: {self.vigia.erro}"
        self.status.setText(f"<span style='color:{cor}'>●</span>  {status}")
        self.detalhe.setText(detalhe)
        self.b_teste.setVisible(bool(par))
        self.b_desparear.setVisible(bool(par))

    def perguntar(self, pedido):
        self.perguntando = True
        self.abrir()
        caixa = QMessageBox(self)
        caixa.setWindowTitle("Parear celular")
        n = pedido["numero"]
        troca = f"<p>Isto substitui o celular atual ({html.escape(self.cfg['par']['nome'])}).</p>" if self.cfg["par"] else ""
        caixa.setText(f"<p><b>{html.escape(pedido['nome'])}</b> quer receber suas notificações.</p>"
                      f"<p>Permita <b>somente</b> se o celular mostrar este número:</p>"
                      f"<p style='font-size:30px'><b>{n[:3]} {n[3:]}</b></p>{troca}")
        sim = caixa.addButton("Permitir", QMessageBox.AcceptRole)
        nao = caixa.addButton("Recusar", QMessageBox.RejectRole)
        caixa.setDefaultButton(nao)
        caixa.setEscapeButton(nao)
        QTimer.singleShot(int(max(1, pedido["expira"] - time.time()) * 1000), caixa.reject)
        caixa.exec()
        if caixa.clickedButton() is sim and time.time() < pedido["expira"]:
            self.cfg["par"] = pedido["par"]
            nucleo.salvar_config(self.cfg)
            pedido["aceito"] = True
        pedido["decidido"].set()
        self.cancelar_internet()
        self.perguntando = False

    def recarregar(self):
        try:
            ids = set(nucleo.apps_registrados())
            horas = nucleo.ultimas_por_app()
        except Exception as e:  # mostra o motivo em vez de lista vazia silenciosa
            QMessageBox.warning(self, "Notifica Celular", f"Não consegui ler a lista de apps:\n{e}")
            ids, horas = set(), {}
        ids |= set(self.cfg["apps"])
        grupos: dict = {}
        for app_id in sorted(ids):
            nome = nome_de(app_id)
            g = grupos.setdefault(sem_acento(nome), {"nome": nome, "ids": [], "hora": 0, "comum": False})
            g["ids"].append(app_id)
            g["hora"] = max(g["hora"], horas.get(app_id, 0))
            g["comum"] |= nome_conhecido(app_id) is not None or app_id in horas
        for g in grupos.values():
            g["marcado"] = any(i in self.cfg["apps"] for i in g["ids"])
            g["sub"] = f"Notificou {quando(g['hora'])}" if g["hora"] else "Sem notificações recentes"
            chave = next((i for i in g["ids"] if i in MENU_INICIAR), None)
            if chave and chave not in self.icones:
                self.icones[chave] = icones.do_windows(chave)
            g["icone"] = self.icones.get(chave) or icones.letra(g["nome"])
        self.apps = sorted(grupos.values(), key=lambda g: (not g["marcado"], -g["hora"], sem_acento(g["nome"])))
        self.desenhar()

    def desenhar(self, *_):
        termo = sem_acento(self.busca.text().strip())
        so_marcados = self.f_marcados.isChecked()
        posicao = self.lista.verticalScrollBar().value()
        self.lista.clear()
        for g in self.apps:
            if so_marcados and not g["marcado"]:
                continue
            if not (g["comum"] or g["marcado"] or self.sistema.isChecked()):
                continue
            if termo and termo not in sem_acento(g["nome"]):
                continue
            item = QListWidgetItem()
            item.setData(Qt.UserRole, g)
            item.setToolTip("\n".join(g["ids"]))
            self.lista.addItem(item)
        self.f_marcados.setText(f"Enviando ({sum(g['marcado'] for g in self.apps)})")
        self.lista.verticalScrollBar().setValue(posicao)

    def alternar(self, item):
        ids = item.data(Qt.UserRole)["ids"]
        g = next(a for a in self.apps if a["ids"] == ids)
        g["marcado"] = not g["marcado"]
        outros = [i for i in self.cfg["apps"] if i not in ids]
        self.cfg["apps"] = outros + (ids if g["marcado"] else [])
        nucleo.salvar_config(self.cfg)
        self.desenhar()

    def outros_destinos(self):
        caixa = destinos.Destinos(self.cfg, self.repassador, self)
        caixa.exec()
        if not caixa.testando:
            caixa.deleteLater()

    def internet(self, ligado):
        self.cfg["internet"] = ligado
        nucleo.salvar_config(self.cfg)

    def parear_internet(self):
        if self.codigo:
            self.cancelar_internet()
        else:
            self.codigo, self.codigo_ate = fora.novo_codigo(), time.time() + 300
            self.parar_internet = threading.Event()
            threading.Thread(target=fora.parear_pela_internet, daemon=True,
                             args=(self.codigo, self.pareamento, self.parar_internet)).start()
        self.tique()

    def cancelar_internet(self):
        if self.codigo:
            self.parar_internet.set()
            self.codigo = ""

    def teste(self):
        self.fila.publicar("Notifica Celular", "Teste", "Se chegou no celular, está funcionando.")

    def desparear(self):
        if QMessageBox.question(self, "Desparear", "O celular vai parar de receber. Continuar?") == QMessageBox.Yes:
            self.cfg["par"] = None
            nucleo.salvar_config(self.cfg)

    def closeEvent(self, e):
        e.ignore()
        self.hide()

    def abrir(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()


def aplicar_tema(app):
    app.setStyle("Fusion")
    COR.update(ESCURO if app.styleHints().colorScheme() == Qt.ColorScheme.Dark else CLARO)
    app.setStyleSheet(QSS.format(**COR))


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    aplicar_tema(app)
    cfg = nucleo.carregar_config()
    fila, estado, pareamento = nucleo.Fila(), {}, nucleo.Pareamento()
    try:
        servidor = nucleo.criar_servidor(cfg, fila, estado=estado, pareamento=pareamento)
    except OSError as e:
        QMessageBox.critical(None, "Notifica Celular",
                             f"A porta {nucleo.PORTA} está ocupada (o programa já está aberto?).\n{e}")
        return
    MENU_INICIAR.update(nomes_do_menu_iniciar())
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    threading.Thread(target=nucleo.responder_buscas, daemon=True).start()
    vigia = nucleo.Vigia(cfg, fila, nome_de)
    vigia.start()
    carteiro = fora.Carteiro(cfg, fila)
    carteiro.start()
    repassador = canais.Repassador(cfg, fila)
    repassador.start()

    janela = Janela(cfg, fila, vigia, estado, pareamento, carteiro, repassador)
    bandeja = QSystemTrayIcon(icone())
    bandeja.setToolTip("Notifica Celular")
    menu = QMenu()
    menu.addAction("Abrir", janela.abrir)
    menu.addAction("Sair", app.quit)
    bandeja.setContextMenu(menu)
    bandeja.activated.connect(lambda r: r == QSystemTrayIcon.Trigger and janela.abrir())
    bandeja.show()
    janela.show()
    app.exec()


if __name__ == "__main__":
    main()
