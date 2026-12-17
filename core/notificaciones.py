"""
Notificaciones opcionales cuando un estudiante pasa a "Ya pagó".

Desactivado por defecto: solo se activa si se define la variable de
entorno UNAD_WEBHOOK_URL (ver config.py). Sirve para webhooks de Slack,
Discord, Teams o un endpoint propio -- envia un POST con JSON simple.
No agrega dependencias nuevas (usa el mismo `requests` que ya se instala).
"""

from core.config import WEBHOOK_NOTIFICACIONES


def notificar_recien_pagados(requests_module, periodo, registros_por_documento, documentos):
    """documentos: lista de numeros de documento que acaban de pasar a
    estado final. registros_por_documento: {documento: registro} para
    poder incluir nombre/programa en el mensaje."""
    if not WEBHOOK_NOTIFICACIONES or not documentos:
        return

    estudiantes = [
        {
            "documento": doc,
            "nombre": registros_por_documento.get(doc, {}).get("nombre", ""),
            "programa": registros_por_documento.get(doc, {}).get("programa", ""),
        }
        for doc in documentos
    ]

    payload = {
        "text": f"{len(documentos)} estudiante(s) pagaron matricula en el periodo {periodo}.",
        "periodo": periodo,
        "estudiantes": estudiantes,
    }

    try:
        requests_module.post(WEBHOOK_NOTIFICACIONES, json=payload, timeout=10)
    except Exception as exc:
        # Una notificacion fallida no debe interrumpir el ciclo principal.
        print(f"Aviso: no se pudo enviar la notificacion webhook: {exc}")
