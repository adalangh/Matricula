"""
Orquesta la logica de negocio: lee las columnas del Excel, decide que
estudiantes hace falta consultar (usando la cache de SQLite), dispara las
consultas en paralelo contra el portal de la UNAD y arma la lista de
"registros" que alimenta tanto el Excel de salida como el dashboard.
"""

import time

import core.almacenamiento as almacenamiento
import core.notificaciones as notificaciones
from core.config import URL_GESTIONAR, USAR_CACHE_RESUELTOS
from core.excel_io import obtener_columna, obtener_columna_condicion, obtener_columna_programa
from core.unad_client import clasificar_estado, codificar_base64, consultar_lote


def estado_visual(estado):
    if estado == "Ya pagó":
        return "pagado"
    if estado == "Ya generó recibo":
        return "generado"
    if estado == "No ha generado datos":
        return "pendiente"
    return "otro"


def construir_registros(requests_module, df, periodo, progreso=None):
    documentos = obtener_columna(df, 0)
    nombres = obtener_columna(df, 1)
    programas = obtener_columna_programa(df)
    condiciones = obtener_columna_condicion(df)
    periodo_base64 = codificar_base64(periodo)

    filas = []
    for i, doc in enumerate(documentos):
        doc = doc.strip()
        if not doc:
            continue
        filas.append({
            "documento": doc,
            "nombre": nombres[i] if i < len(nombres) else "",
            "programa": programas[i] if i < len(programas) else "",
            "condicion": condiciones[i] if i < len(condiciones) else "",
        })

    if not filas:
        raise ValueError("El Excel cargado no contiene documentos validos en la primera columna.")

    print(f"\nIniciando validacion de {len(filas)} estudiantes en periodo {periodo}...\n")
    tiempo_inicio = time.time()

    # --- CACHE: separa quienes ya quedaron en un estado final en una
    # corrida anterior (no hace falta volver a consultarlos) de quienes
    # si necesitan consulta nueva. ---
    estados_cacheados = almacenamiento.obtener_estados_cacheados(periodo) if USAR_CACHE_RESUELTOS else {}
    documentos_a_consultar = [fila["documento"] for fila in filas if fila["documento"] not in estados_cacheados]

    if estados_cacheados:
        print(f"{len(estados_cacheados)} estudiante(s) ya estaban resueltos en corridas anteriores (se usa cache).")

    total = len(filas)
    if progreso:
        progreso.actualizar(0, "Validando documentos", f"Preparando {total} estudiante(s)...")

    completados_cache = len(filas) - len(documentos_a_consultar)

    def _reportar_progreso(completados, total_consultas, doc, estado):
        avance = completados_cache + completados
        tiempo_transcurrido = int(time.time() - tiempo_inicio)
        if progreso:
            progreso.actualizar(avance, "Validando documentos", f"Documento {avance} de {total} | {estado}")
        print(
            f"[{avance}/{total}] Documento: {doc} | periodo {periodo}: {estado} | "
            f"{int((avance / total) * 100)}% completado | {tiempo_transcurrido}s"
        )

    resultados_frescos = consultar_lote(
        requests_module, documentos_a_consultar, periodo_base64, progreso_callback=_reportar_progreso
    )

    # --- Ensambla los registros finales combinando cache + resultados nuevos. ---
    registros = []
    estados_para_guardar = {}
    for fila in filas:
        doc = fila["documento"]
        if doc in estados_cacheados:
            estado = estados_cacheados[doc]
            doc_base64 = codificar_base64(doc)
            url = f"(cache) sin nueva consulta - ultimo estado conocido"
        else:
            estado, url, doc_base64 = resultados_frescos.get(doc, ("Sin datos detectables", "", codificar_base64(doc)))

        estados_para_guardar[doc] = estado
        registros.append({
            "documento": doc,
            "nombre": fila["nombre"],
            "programa": fila["programa"],
            "condicion": fila["condicion"],
            "estado": estado,
            "estado_visual": estado_visual(estado),
            "documento_base64": doc_base64,
            "periodo_base64": periodo_base64,
            "url_consulta": url,
            "url_gestionar": URL_GESTIONAR if estado == "No ha generado datos" else "",
        })

    # --- Notificaciones + persistencia de estado/historial ---
    registros_por_doc = {r["documento"]: r for r in registros}
    recien_pagados = almacenamiento.detectar_cambios_a_pagado(periodo, estados_para_guardar)
    if recien_pagados:
        notificaciones.notificar_recien_pagados(requests_module, periodo, registros_por_doc, recien_pagados)

    almacenamiento.guardar_estados(periodo, estados_para_guardar)

    return registros
