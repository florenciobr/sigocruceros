"""Cifrado en reposo de datos personales sensibles (RFC, CURP, NSS, CLABE).

La llave viene de la variable CIFRADO_LLAVE (una o varias llaves Fernet separadas por coma; la primera cifra y
todas descifran, para poder rotarla). Si no está definida, se deriva de SECRET_KEY: en ese caso NO se debe
cambiar SECRET_KEY sin antes definir CIFRADO_LLAVE con la llave derivada (comando `manage.py llave_cifrado`).
"""

import base64
import hashlib
from functools import lru_cache

from django.conf import settings
from django.db import models

PREFIJO = "enc1:"


def llave_derivada() -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(("sici-cifrado:" + settings.SECRET_KEY).encode()).digest()).decode()


@lru_cache(maxsize=4)
def _fernet(llaves: str):
    from cryptography.fernet import Fernet, MultiFernet

    return MultiFernet([Fernet(k.strip().encode()) for k in llaves.split(",") if k.strip()])


def _f():
    return _fernet(getattr(settings, "CIFRADO_LLAVE", "") or llave_derivada())


def cifrar(texto: str) -> str:
    if not texto or texto.startswith(PREFIJO):
        return texto
    return PREFIJO + _f().encrypt(texto.encode()).decode()


def descifrar(valor: str) -> str:
    if not valor or not valor.startswith(PREFIJO):
        return valor  # valor antiguo sin cifrar
    return _f().decrypt(valor[len(PREFIJO):].encode()).decode()


class CampoCifrado(models.CharField):
    """CharField que se guarda cifrado en la base; en Python se ve el texto normal."""

    def __init__(self, *args, limite=None, **kwargs):
        self.limite = limite
        kwargs.setdefault("max_length", 255)
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        if self.limite:
            kwargs["limite"] = self.limite
        return name, path, args, kwargs

    def from_db_value(self, value, expression, connection):
        return descifrar(value) if value else value

    def to_python(self, value):
        return descifrar(value) if isinstance(value, str) else value

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        return cifrar(value) if value else value

    def formfield(self, **kwargs):
        f = super().formfield(**kwargs)
        if self.limite:
            f.max_length = self.limite
            f.widget.attrs["maxlength"] = str(self.limite)
        return f
