"""
Cliente de consultas al portal de la UNAD (rca.unad.edu.co).

Cambios clave respecto al script original:
  1. Las consultas se hacen en paralelo (ThreadPoolExecutor) en vez de una
     por una -> el tiempo total pasa de ser O(n * timeout) a acercarse a
     O(n / concurrencia).
  2. Cada consulta reintenta con backoff exponencial ante errores de red o
     respuestas 5xx, en vez de marcar "Error" a la primera falla.
  3. Si el HTML de respuesta no coincide con ningun patron conocido, se deja
     constancia en un log aparte (en vez de perderse en "Sin datos
     detectables") para poder detectar rapido si la UNAD cambio el portal.
"""

import base64
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

_LOG_LOCK = threading.Lock()

from core.config import (
    ARCHIVO_LOG_RESPUESTAS_DESCONOCIDAS,
    BACKOFF_BASE_SEGUNDOS,
    CONCURRENCIA_MAXIMA,
    REINTENTOS_MAXIMOS,
    TIMEOUT_SEGUNDOS,
    URL_BASE,
)

# Patrones de texto (ya en minusculas) que identifican cada estado posible
# en la respuesta HTML del portal. Centralizados aqui para que, si la UNAD
# cambia una palabra en su pagina, solo haya que tocar esta lista.
PATRONES_ESTADO = (
    ("no se encontraron datos", "No ha generado datos"),
    ("ya la factura fue pagada", "Ya pagó"),
    ("se ha encontrado la factura", "Ya generó recibo"),
)


def codificar_base64(valor):
    return base64.b64encode(str(valor).strip().encode()).decode()


def clasificar_estado(html_respuesta):
    for patron, estado in PATRONES_ESTADO:
        if patron in html_respuesta:
            return estado
    return "Sin datos detectables"


def _registrar_respuesta_desconocida(documento, url, html_respuesta):
    try:
        with _LOG_LOCK:
            with open(ARCHIVO_LOG_RESPUESTAS_DESCONOCIDAS, "a", encoding="utf-8") as f:
                f.write(
                    f"[{datetime.now().isoformat(timespec='seconds')}] documento={documento} url={url}\n"
                    f"{html_respuesta[:800]}\n{'-' * 80}\n"
                )
    except Exception:
        # El logging nunca debe tumbar el proceso principal.
        pass


def consultar_estudiante(requests_module, documento, periodo_base64, timeout=TIMEOUT_SEGUNDOS,
                          reintentos=REINTENTOS_MAXIMOS):
    """Consulta un solo documento contra el portal, con reintentos y backoff
    exponencial ante fallas de red o respuestas de servidor (5xx).
    Devuelve (estado, url, doc_base64).
    """
    doc_base64 = codificar_base64(documento)
    url = f"{URL_BASE}?d={doc_base64}&p={periodo_base64}"

    ultimo_error = None
    for intento in range(1, reintentos + 1):
        try:
            response = requests_module.get(url, timeout=timeout)
            if response.status_code >= 500:
                raise RuntimeError(f"HTTP {response.status_code}")

            html_respuesta = response.text.lower()
            estado = clasificar_estado(html_respuesta)
            if estado == "Sin datos detectables":
                _registrar_respuesta_desconocida(documento, url, html_respuesta)
            return estado, url, doc_base64
        except Exception as exc:
            ultimo_error = exc
            if intento < reintentos:
                time.sleep(BACKOFF_BASE_SEGUNDOS * (2 ** (intento - 1)))

    return f"Error: {ultimo_error}", url, doc_base64


def consultar_lote(requests_module, documentos, periodo_base64, progreso_callback=None,
                    concurrencia=CONCURRENCIA_MAXIMA, cancel_event=None):
    """Consulta una lista de documentos en paralelo.

    progreso_callback(completados, total, documento, estado) se llama cada
    vez que una consulta termina, para poder actualizar la barra de
    progreso / consola en tiempo real sin importar el orden de llegada.

    Devuelve un dict {documento: (estado, url, doc_base64)}.
    """
    resultados = {}
    total = len(documentos)
    if total == 0:
        return resultados

    completados = 0
    with ThreadPoolExecutor(max_workers=max(1, concurrencia)) as executor:
        futuros = {
            executor.submit(consultar_estudiante, requests_module, doc, periodo_base64): doc
            for doc in documentos
        }
        for futuro in as_completed(futuros):
            if cancel_event and cancel_event.is_set():
                for pendiente in futuros:
                    pendiente.cancel()
                break
            doc = futuros[futuro]
            try:
                resultados[doc] = futuro.result()
            except Exception as exc:  # salvaguarda extra, no deberia ocurrir
                resultados[doc] = (f"Error: {exc}", "", "")
            completados += 1
            if progreso_callback:
                progreso_callback(completados, total, doc, resultados[doc][0])

    return resultados
