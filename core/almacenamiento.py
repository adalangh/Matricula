"""
Persistencia ligera en SQLite (sin dependencias externas nuevas: sqlite3
viene incluido en la libreria estandar de Python).

Resuelve dos cosas que el script original no hacia:

  1. CACHE: si un estudiante ya salio "Ya pagó" en una corrida anterior,
     no tiene sentido volver a consultarlo cada ciclo -> ahorra tiempo y
     carga sobre el portal de la UNAD.
  2. HISTORIAL: cada corrida queda registrada (fecha, periodo, conteos por
     estado) para poder mostrar una tendencia en el dashboard, en vez de
     ver solo la "foto" del momento actual.
"""

import sqlite3
from contextlib import closing
from datetime import datetime

from core.config import ARCHIVO_BASE_DATOS, ESTADOS_FINALES


def _conectar():
    ARCHIVO_BASE_DATOS.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(ARCHIVO_BASE_DATOS)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS estado_estudiante (
            documento TEXT NOT NULL,
            periodo TEXT NOT NULL,
            estado TEXT NOT NULL,
            actualizado_en TEXT NOT NULL,
            PRIMARY KEY (documento, periodo)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS historial_corridas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            periodo TEXT NOT NULL,
            numero_actualizacion INTEGER NOT NULL,
            fecha TEXT NOT NULL,
            total INTEGER NOT NULL,
            pagados INTEGER NOT NULL,
            generados INTEGER NOT NULL,
            pendientes INTEGER NOT NULL
        )
        """
    )
    return conn


def obtener_estados_cacheados(periodo):
    """Devuelve {documento: estado} solo para estudiantes cuyo estado ya
    quedo en un estado final (ej. "Ya pagó") en una corrida anterior."""
    placeholders = ",".join("?" for _ in ESTADOS_FINALES)
    with closing(_conectar()) as conn:
        filas = conn.execute(
            f"SELECT documento, estado FROM estado_estudiante "
            f"WHERE periodo = ? AND estado IN ({placeholders})",
            (periodo, *ESTADOS_FINALES),
        ).fetchall()
    return {documento: estado for documento, estado in filas}


def guardar_estados(periodo, estados_por_documento):
    """estados_por_documento: {documento: estado}. Sobrescribe el estado
    guardado para cada documento+periodo (upsert)."""
    ahora = datetime.now().isoformat(timespec="seconds")
    with closing(_conectar()) as conn:
        conn.executemany(
            """
            INSERT INTO estado_estudiante (documento, periodo, estado, actualizado_en)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(documento, periodo) DO UPDATE SET
                estado = excluded.estado,
                actualizado_en = excluded.actualizado_en
            """,
            [(doc, periodo, estado, ahora) for doc, estado in estados_por_documento.items()],
        )
        conn.commit()


def detectar_cambios_a_pagado(periodo, estados_por_documento):
    """Compara contra lo guardado previamente y devuelve la lista de
    documentos que ACABAN de pasar a un estado final (ej. "Ya pagó") en
    esta corrida. Util para disparar notificaciones."""
    with closing(_conectar()) as conn:
        filas = conn.execute(
            "SELECT documento, estado FROM estado_estudiante WHERE periodo = ?",
            (periodo,),
        ).fetchall()
    estado_previo = dict(filas)

    recien_pagados = []
    for doc, estado_nuevo in estados_por_documento.items():
        if estado_nuevo in ESTADOS_FINALES and estado_previo.get(doc) != estado_nuevo:
            recien_pagados.append(doc)
    return recien_pagados


def obtener_siguiente_numero_actualizacion(periodo):
    """Consulta cual fue la ultima actualizacion guardada para este periodo
    y devuelve el siguiente numero. Esto es lo que permite que, si el
    script se detiene hoy y se vuelve a correr mañana, la numeracion (y el
    dashboard) continuen donde se quedaron en vez de reiniciar en #1."""
    with closing(_conectar()) as conn:
        fila = conn.execute(
            "SELECT MAX(numero_actualizacion) FROM historial_corridas WHERE periodo = ?",
            (periodo,),
        ).fetchone()
    ultimo = fila[0] if fila and fila[0] is not None else 0
    return ultimo + 1


def registrar_corrida(periodo, numero_actualizacion, resumen):
    with closing(_conectar()) as conn:
        conn.execute(
            """
            INSERT INTO historial_corridas
                (periodo, numero_actualizacion, fecha, total, pagados, generados, pendientes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                periodo,
                numero_actualizacion,
                datetime.now().isoformat(timespec="seconds"),
                sum(resumen.values()),
                resumen.get("Ya pagó", 0),
                resumen.get("Ya generó recibo", 0),
                resumen.get("No ha generado datos", 0),
            ),
        )
        conn.commit()


def obtener_historial(periodo, limite=100):
    """Devuelve las ultimas `limite` corridas del periodo, en orden
    cronologico, como lista de dicts listos para graficar."""
    with closing(_conectar()) as conn:
        filas = conn.execute(
            """
            SELECT fecha, numero_actualizacion, total, pagados, generados, pendientes
            FROM historial_corridas
            WHERE periodo = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (periodo, limite),
        ).fetchall()

    columnas = ("fecha", "numero_actualizacion", "total", "pagados", "generados", "pendientes")
    return [dict(zip(columnas, fila)) for fila in reversed(filas)]
