# Notifica Celular

Leva as notificações do Windows para o Android, escolhendo quais apps enviar.

- Rede local direta, com pareamento conferido por número nas duas telas (ECDH + AES-GCM).
- Fora de casa pelo [ntfy.sh](https://ntfy.sh), cifrado de ponta a ponta.
- Cópias opcionais para Telegram, Discord, Gmail e WhatsApp (CallMeBot).

## Usar
Windows: Python 3.10+ com `pip install PySide6 cryptography` e abra `Abrir Notifica Celular.bat`.
Android: instale o APK da página de Releases.

Passo a passo em [LEIA-ME.txt](LEIA-ME.txt). Compilar o APK: `pwsh android\compilar.ps1`
(precisa do Android SDK; o script cria a sua própria chave de assinatura).
