"""Envío de correo por Microsoft Graph (Microsoft 365 / Office 365) con OAuth.

Usa el flujo "client credentials" de una aplicación registrada en Microsoft Entra ID con el
permiso de aplicación Mail.Send. No requiere SMTP ni contraseña de buzón.

Variables: MS_TENANT_ID, MS_CLIENT_ID, MS_CLIENT_SECRET, MS_REMITENTE (buzón que envía).
"""

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parseaddr

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

log = logging.getLogger(__name__)
_lock = threading.Lock()
_token = {"valor": None, "expira": 0.0}


class ErrorGraph(Exception):
    pass


def _post(url, data, headers):
    if not url.startswith("https://"):
        raise ErrorGraph("Solo se permiten direcciones https.")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            cuerpo = r.read()
            return r.status, (json.loads(cuerpo) if cuerpo else {})
    except urllib.error.HTTPError as e:
        detalle = e.read().decode(errors="replace")[:500]
        raise ErrorGraph(f"HTTP {e.code}: {detalle}") from None


def obtener_token():
    with _lock:
        if _token["valor"] and time.time() < _token["expira"] - 60:
            return _token["valor"]
        url = f"https://login.microsoftonline.com/{settings.MS_TENANT_ID}/oauth2/v2.0/token"
        data = urllib.parse.urlencode({
            "client_id": settings.MS_CLIENT_ID,
            "client_secret": settings.MS_CLIENT_SECRET,
            "scope": "https://graph.microsoft.com/.default",
            "grant_type": "client_credentials",
        }).encode()
        _, res = _post(url, data, {"Content-Type": "application/x-www-form-urlencoded"})
        _token["valor"] = res["access_token"]
        _token["expira"] = time.time() + int(res.get("expires_in", 3600))
        return _token["valor"]


class GraphEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        enviados = 0
        for m in email_messages:
            try:
                self._enviar(m)
                enviados += 1
            except Exception:
                log.exception("No se pudo enviar el correo por Microsoft Graph")
                if not self.fail_silently:
                    raise
        return enviados

    def _enviar(self, m):
        remitente = settings.MS_REMITENTE or parseaddr(m.from_email or settings.DEFAULT_FROM_EMAIL)[1]
        cuerpo = {
            "message": {
                "subject": m.subject,
                "body": {"contentType": "Text", "content": m.body},
                "toRecipients": [{"emailAddress": {"address": a}} for a in m.to],
            },
            "saveToSentItems": False,
        }
        if m.cc:
            cuerpo["message"]["ccRecipients"] = [{"emailAddress": {"address": a}} for a in m.cc]
        url = f"https://graph.microsoft.com/v1.0/users/{urllib.parse.quote(remitente)}/sendMail"
        _post(url, json.dumps(cuerpo).encode(), {
            "Authorization": f"Bearer {obtener_token()}",
            "Content-Type": "application/json",
        })
