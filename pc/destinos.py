"""Janela "Outros destinos": configurar e testar cada um. Só liga se o teste passar."""
import threading

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget)

import canais
import nucleo

# nome -> (título, instruções, campos (chave, rótulo, é segredo))
FICHAS = {
    "telegram": ("Telegram",
                 "1. No Telegram, fale com @BotFather, envie /newbot e copie o token.\n"
                 "2. Abra o bot criado e mande um \"oi\".\n3. Cole o token aqui e clique em Salvar e testar.",
                 [("token", "Token do bot", True)]),
    "discord": ("Discord",
                "No seu servidor: canal > Editar canal > Integrações > Webhooks > Novo webhook > "
                "Copiar URL. Cole aqui.", [("webhook", "URL do webhook", True)]),
    "gmail": ("Gmail",
              "Ative a verificação em duas etapas na conta Google e crie uma Senha de app em\n"
              "myaccount.google.com/apppasswords. Não use a senha normal.",
              [("usuario", "Seu Gmail", False), ("senha", "Senha de app", True),
               ("destino", "Enviar para (vazio = você mesmo)", False)]),
    "whatsapp": ("WhatsApp",
                 "Usa o serviço gratuito CallMeBot (de terceiros, uso pessoal).\n"
                 "Siga callmebot.com/blog/free-api-whatsapp-messages para receber sua chave.\n"
                 "Às vezes o robô deles está lotado e não aceita novos cadastros.",
                 [("telefone", "Seu número com +55 e DDD", False), ("apikey", "Chave (apikey)", True)]),
}


class Destinos(QDialog):
    def __init__(self, cfg, repassador, pai=None):
        super().__init__(pai)
        self.cfg, self.repassador = cfg, repassador
        self.resultado = None
        self.testando = False
        self.setWindowTitle("Outros destinos")
        self.resize(480, 420)
        v = QVBoxLayout(self)
        aviso = QLabel("O texto das notificações dos apps ligados é enviado ao serviço escolhido.",
                       objectName="suave", wordWrap=True)
        v.addWidget(aviso)
        abas = QTabWidget()
        v.addWidget(abas)
        self.abas = {}
        for nome, (titulo, ajuda, campos) in FICHAS.items():
            salvo = cfg.get("canais", {}).get(nome, {})
            pagina = QWidget()
            p = QVBoxLayout(pagina)
            p.addWidget(QLabel(ajuda, wordWrap=True, objectName="suave"))
            entradas = {}
            for chave, rotulo, segredo in campos:
                e = QLineEdit(placeholderText=rotulo + (" (já salvo)" if segredo and salvo.get(chave) else ""))
                if segredo:
                    e.setEchoMode(QLineEdit.Password)
                else:
                    e.setText(salvo.get(chave, ""))
                p.addWidget(e)
                entradas[chave] = (e, segredo)
            estado = QLabel("Ligado" if salvo.get("ligado") else "Desligado", wordWrap=True)
            h = QHBoxLayout()
            testar = QPushButton("Salvar e testar", objectName="principal")
            testar.clicked.connect(lambda _=False, n=nome: self.testar(n))
            desligar = QPushButton("Desligar")
            desligar.clicked.connect(lambda _=False, n=nome: self.desligar(n))
            h.addWidget(testar)
            h.addWidget(desligar)
            h.addStretch()
            p.addLayout(h)
            p.addWidget(estado)
            p.addStretch()
            abas.addTab(pagina, titulo)
            self.abas[nome] = (entradas, estado, testar)
        t = QTimer(self)
        t.timeout.connect(self.conferir)
        t.start(300)

    def testar(self, nome):
        if self.testando:
            return  # um teste por vez, senão o resultado de um se perde
        entradas, estado, botao = self.abas[nome]
        dados = dict(self.cfg.get("canais", {}).get(nome, {}))
        try:
            for chave, (campo, segredo) in entradas.items():
                valor = campo.text().strip()
                if segredo and valor:
                    dados[chave] = canais.proteger(valor)
                elif not segredo:
                    dados[chave] = valor
            faltam = [c for c in entradas if c != "destino" and not dados.get(c)]
        except OSError as e:
            estado.setText(str(e))
            return
        if faltam:
            estado.setText("Preencha todos os campos.")
            return
        dados["ligado"] = False
        self.testando = True
        botao.setEnabled(False)
        estado.setText("Testando...")

        def rodar():
            try:
                if nome == "telegram" and (entradas["token"][0].text().strip() or not dados.get("chat")):
                    dados["chat"] = canais.telegram_descobrir_chat(canais.abrir(dados["token"]))
                canais.ENVIAR[nome](dados, "Notifica Celular: teste", "Se chegou aqui, está funcionando.")
                self.resultado = (nome, dados, "")
            except Exception as e:
                self.resultado = (nome, dados, canais.explicar(e))

        threading.Thread(target=rodar, daemon=True).start()

    def conferir(self):
        if not self.resultado:
            return
        nome, dados, erro = self.resultado
        self.resultado = None
        self.testando = False
        entradas, estado, botao = self.abas[nome]
        botao.setEnabled(True)
        dados["ligado"] = not erro
        self.cfg.setdefault("canais", {})[nome] = dados
        nucleo.salvar_config(self.cfg)
        estado.setText(f"Não funcionou: {erro}" if erro else "Teste enviado. Confira se chegou. Ligado.")
        if not erro:
            for campo, segredo in entradas.values():
                if segredo:
                    campo.clear()

    def desligar(self, nome):
        c = self.cfg.get("canais", {}).get(nome)
        if c:
            c["ligado"] = False
            nucleo.salvar_config(self.cfg)
        self.repassador.erros.pop(nome, None)
        self.abas[nome][1].setText("Desligado")
