"""
Lectura del Excel de entrada (listado de estudiantes) y escritura del Excel
de resultados.
"""

from core.config import ARCHIVO_EXCEL_SALIDA


def obtener_columna(df, indice):
    if df.shape[1] > indice:
        return df.iloc[:, indice].fillna("").astype(str).str.strip().tolist()
    return [""] * len(df)


def obtener_columna_programa(df):
    candidatos = ("programa", "program", "carrera")
    for columna in df.columns:
        nombre = str(columna).strip().lower()
        if any(candidato in nombre for candidato in candidatos):
            return df[columna].fillna("").astype(str).str.strip().tolist()
    if df.shape[1] > 2:
        return obtener_columna(df, 2)
    return [""] * len(df)


def obtener_columna_condicion(df):
    candidatos = ("condicion", "condición", "antiguedad", "antigüedad")
    for columna in df.columns:
        nombre = str(columna).strip().lower()
        if any(candidato in nombre for candidato in candidatos):
            return df[columna].fillna("").astype(str).str.strip().tolist()
    return [""] * len(df)


def generar_excel_salida(df_origen, registros, periodo, progreso=None):
    documentos_validos = {registro["documento"] for registro in registros}
    df_salida = df_origen.copy()
    df_salida = df_salida[
        df_salida.iloc[:, 0].fillna("").astype(str).str.strip().isin(documentos_validos)
    ].copy()

    columnas_calculadas = {
        "URL consulta": [r["url_consulta"] for r in registros],
        "Documento base64": [r["documento_base64"] for r in registros],
        f"Resultado {periodo}": [r["estado"] for r in registros],
        "Condición": [r["condicion"] for r in registros],
    }

    for nombre_columna in columnas_calculadas:
        if nombre_columna in df_salida.columns:
            df_salida = df_salida.drop(columns=[nombre_columna])

    df_salida.insert(0, "URL consulta", columnas_calculadas["URL consulta"])
    df_salida.insert(0, "Documento base64", columnas_calculadas["Documento base64"])
    df_salida.insert(0, f"Resultado {periodo}", columnas_calculadas[f"Resultado {periodo}"])
    df_salida.insert(0, "Condición", columnas_calculadas["Condición"])

    if progreso:
        progreso.actualizar(len(registros), "Guardando Excel", f"Escribiendo {ARCHIVO_EXCEL_SALIDA.name}...")
    df_salida.to_excel(ARCHIVO_EXCEL_SALIDA, index=False)
    print(f"Excel actualizado en: {ARCHIVO_EXCEL_SALIDA}")
