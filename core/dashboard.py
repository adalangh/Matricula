"""
Generacion del dashboard HTML autonomo (HTML + CSS + JS embebidos, sin
depender de un servidor). Incluye:
  - Conteo real de 4 estados (sin ocultar errores/desconocidos como "Ya pagó").
  - Modo oscuro completo (incluidos inputs, tabla, botones y grafico SVG).
  - Topbar alineada, fallback offline para el logo y cuenta regresiva con
    persistencia de filtros/pagina/orden en sessionStorage.
  - Deltas respecto a la corrida anterior y grafico de tendencia con eje Y,
    puntos interactivos y tooltips.
  - Torta SVG robusta (soporta 100% en un solo estado) y estado de revision.
  - Tabla interactiva con ordenamiento por columna, busqueda con debounce,
    boton para limpiar filtros, exportacion CSV y badge "Desde caché".
  - Escape HTML seguro en Python y JS + serializacion JSON protegida contra
    ruptura de <script> / XSS.
"""

import json
from html import escape
from pathlib import Path

ESTADO_PENDIENTE = "No ha generado datos"
ESTADO_PAGADO = "Ya pagó"
ESTADO_GENERADO = "Ya generó recibo"
ESTADO_OTRO = "Error / Revisión"
ESTADOS_PRINCIPALES = (ESTADO_PENDIENTE, ESTADO_PAGADO, ESTADO_GENERADO)

# Logo SVG compacto embebido como fallback en caso de abrir el HTML sin internet.
LOGO_FALLBACK_DATA_URI = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='96' height='36' viewBox='0 0 96 36'%3E"
    "%3Crect width='96' height='36' rx='6' fill='%23003366'/%3E"
    "%3Ctext x='48' y='24' font-family='Arial,sans-serif' font-size='16' font-weight='700' "
    "text-anchor='middle' fill='%23ffffff'%3EUNAD%3C/text%3E"
    "%3Crect x='14' y='28' width='68' height='3' rx='1.5' fill='%23F7941D'/%3E%3C/svg%3E"
)


def construir_resumen(registros):
    resumen = {
        ESTADO_PAGADO: 0,
        ESTADO_GENERADO: 0,
        ESTADO_PENDIENTE: 0,
        ESTADO_OTRO: 0,
    }
    for registro in registros:
        estado = registro["estado"]
        if estado in (ESTADO_PAGADO, ESTADO_GENERADO, ESTADO_PENDIENTE):
            resumen[estado] += 1
        else:
            resumen[ESTADO_OTRO] += 1
    return resumen


def _serializar_json_para_script(datos):
    """Serializa datos a JSON seguro para incrustar dentro de <script>."""
    texto = json.dumps(datos, ensure_ascii=False)
    return (
        texto.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _obtener_corrida_previa(historial, numero_actualizacion):
    if not historial:
        return None
    ultima = historial[-1]
    if ultima.get("numero_actualizacion") == numero_actualizacion:
        return historial[-2] if len(historial) >= 2 else None
    return ultima


def _render_delta(actual, previo, num_prev, positivo_es_bueno=True):
    if previo is None:
        return ""
    diff = actual - previo
    if diff == 0:
        return f'<em class="stat-delta is-flat">Sin cambio vs #{num_prev}</em>'
    signo = "+" if diff > 0 else "−"
    es_bueno = (diff > 0) == positivo_es_bueno
    clase = "is-good" if es_bueno else "is-warn"
    return f'<em class="stat-delta {clase}">{signo}{abs(diff)} vs #{num_prev}</em>'


def _sparkline_svg(historial, clave, color):
    """Mini grafico de linea (sin ejes) para el fondo de una tarjeta de
    indicador, mostrando la tendencia reciente de esa metrica. Devuelve ""
    si no hay al menos 2 puntos de historial."""
    if not historial or len(historial) < 2:
        return ""

    puntos_valores = [h.get(clave, 0) for h in historial[-12:]]
    ancho, alto = 120, 34
    maximo = max(puntos_valores)
    minimo = min(puntos_valores)
    rango = (maximo - minimo) or 1
    n = len(puntos_valores)
    paso_x = ancho / max(1, n - 1)

    puntos = []
    for i, valor in enumerate(puntos_valores):
        x = i * paso_x
        if maximo == minimo:
            y = alto / 2
        else:
            y = alto - ((valor - minimo) / rango) * (alto - 6) - 3
        puntos.append(f"{x:.1f},{y:.1f}")

    return (
        f'<svg class="stat-sparkline" viewBox="0 0 {ancho} {alto}" preserveAspectRatio="none" aria-hidden="true">'
        f'<polyline points="{" ".join(puntos)}" fill="none" stroke="{color}" '
        f'stroke-width="2" stroke-linejoin="round" stroke-linecap="round" opacity="0.55" /></svg>'
    )


def _construir_seccion_tendencia(historial):
    """Grafico de lineas SVG con eje Y numerico, puntos interactivos y
    tooltip de resumen por corrida. Se omite si hay menos de 2 puntos."""
    if not historial or len(historial) < 2:
        return ""

    ancho, alto = 760, 240
    margen_izq, margen_der, margen_top, margen_bot = 48, 20, 18, 34
    plot_ancho = ancho - margen_izq - margen_der
    plot_alto = alto - margen_top - margen_bot

    max_valor = max(
        (
            max(
                h.get("total", 0),
                h.get("pagados", 0),
                h.get("generados", 0),
                h.get("pendientes", 0),
                h.get("otros", 0),
            )
            for h in historial
        ),
        default=1,
    ) or 1

    # Redondear el tope del eje Y para tener etiquetas limpias.
    if max_valor <= 10:
        eje_max = max_valor
    elif max_valor <= 100:
        eje_max = ((max_valor + 9) // 10) * 10
    else:
        eje_max = ((max_valor + 49) // 50) * 50

    n = len(historial)
    paso_x = plot_ancho / max(1, n - 1)

    tiene_otros = any(h.get("otros", 0) > 0 for h in historial)
    series = [
        ("pagados", "var(--pagado)", ESTADO_PAGADO, False),
        ("generados", "var(--generado)", ESTADO_GENERADO, False),
        ("pendientes", "var(--pendiente)", ESTADO_PENDIENTE, False),
    ]
    if tiene_otros:
        series.append(("otros", "var(--revision)", ESTADO_OTRO, True))

    def coord_xy(i, valor):
        x = margen_izq + i * paso_x
        y = margen_top + plot_alto - (valor / eje_max) * plot_alto
        return x, y

    lineas_svg_partes = []
    for clave, color, _, discontinua in series:
        pts = [f"{coord_xy(i, h.get(clave, 0))[0]:.1f},{coord_xy(i, h.get(clave, 0))[1]:.1f}" for i, h in enumerate(historial)]
        dash = ' stroke-dasharray="5 4"' if discontinua else ""
        lineas_svg_partes.append(
            f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" '
            f'stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"{dash} />'
        )

    # Puntos y zonas interactivas para tooltip por corrida.
    puntos_svg_partes = []
    mostrar_puntos_fijos = n <= 30
    for i, h in enumerate(historial):
        x_col = margen_izq + i * paso_x
        num = h.get("numero_actualizacion", i + 1)
        fecha = escape(str(h.get("fecha", ""))[:16].replace("T", " "))
        pag = h.get("pagados", 0)
        gen = h.get("generados", 0)
        pen = h.get("pendientes", 0)
        otr = h.get("otros", 0)
        detalle = f"#{num} · {fecha} — Pagados: {pag} · Recibo: {gen} · Pendientes: {pen}"
        if tiene_otros:
            detalle += f" · Revisión: {otr}"

        if mostrar_puntos_fijos:
            for clave, color, _, _ in series:
                _, y_pt = coord_xy(i, h.get(clave, 0))
                puntos_svg_partes.append(
                    f'<circle cx="{x_col:.1f}" cy="{y_pt:.1f}" r="3.2" fill="{color}" '
                    f'stroke="var(--panel)" stroke-width="1.5" />'
                )

        hit_ancho = max(12.0, paso_x)
        puntos_svg_partes.append(
            f'<rect class="tendencia-hit" x="{x_col - hit_ancho / 2:.1f}" y="{margen_top}" '
            f'width="{hit_ancho:.1f}" height="{plot_alto}" fill="transparent" '
            f'data-num="{escape(str(num))}" data-fecha="{fecha}" '
            f'data-pagados="{pag}" data-generados="{gen}" data-pendientes="{pen}" data-otros="{otr}">'
            f'<title>{escape(detalle)}</title></rect>'
        )

    # Lineas guia y etiquetas del eje Y (0, 50%, 100%).
    guias_partes = []
    for frac in (0, 0.5, 1):
        y = margen_top + plot_alto * frac
        valor_eje = int(round(eje_max * (1 - frac)))
        dash_guia = ' stroke-dasharray="4 4"' if frac == 0.5 else ""
        guias_partes.append(
            f'<line x1="{margen_izq}" y1="{y:.1f}" x2="{ancho - margen_der}" y2="{y:.1f}" '
            f'stroke="var(--border)" stroke-width="1"{dash_guia} />'
        )
        guias_partes.append(
            f'<text x="{margen_izq - 8}" y="{y + 4:.1f}" text-anchor="end" '
            f'font-size="11" fill="var(--muted)" class="tendencia-axis-label">{valor_eje}</text>'
        )

    # Etiquetas del eje X (inicio, medio si >=3 puntos, fin).
    indices_eje_x = [0, n - 1] if n < 3 else [0, n // 2, n - 1]
    etiquetas_x_partes = []
    for idx in indices_eje_x:
        h = historial[idx]
        x_lbl = margen_izq + idx * paso_x
        anchor = "start" if idx == 0 else ("end" if idx == n - 1 else "middle")
        num_lbl = h.get("numero_actualizacion", idx + 1)
        fecha_corta = escape(str(h.get("fecha", ""))[:16].replace("T", " "))
        etiquetas_x_partes.append(
            f'<text x="{x_lbl:.1f}" y="{alto - 10}" text-anchor="{anchor}" '
            f'font-size="11" fill="var(--muted)" class="tendencia-axis-label">#{num_lbl} · {fecha_corta}</text>'
        )

    leyenda_html = "".join(
        f'<span><i class="tendencia-swatch" style="background:{color}"></i>{escape(etiqueta)}</span>'
        for _, color, etiqueta, _ in series
    )

    return f"""
    <section class="tendencia-panel">
      <div class="tendencia-header">
        <div>
          <h2>Tendencia histórica</h2>
          <p>Evolución de las últimas {n} actualizaciones guardadas para este período.</p>
        </div>
        <div id="tendenciaTooltip" class="tendencia-tooltip" aria-live="polite">
          Pasa el cursor sobre la gráfica para ver el detalle de cada corrida.
        </div>
      </div>
      <div class="tendencia-chart-wrap">
        <svg id="tendenciaChart" viewBox="0 0 {ancho} {alto}" width="100%" height="240" role="img" aria-label="Tendencia histórica de estados">
          {"".join(guias_partes)}
          {"".join(lineas_svg_partes)}
          {"".join(puntos_svg_partes)}
          {"".join(etiquetas_x_partes)}
        </svg>
      </div>
      <div class="tendencia-legend">{leyenda_html}</div>
    </section>
    """


def generar_dashboard_html(
    registros,
    ruta_html,
    intervalo_minutos,
    fecha_actualizacion,
    periodo,
    numero_actualizacion,
    progreso=None,
    historial=None,
):
    resumen = construir_resumen(registros)
    total = len(registros)
    pendientes = resumen[ESTADO_PENDIENTE]
    pagados = resumen[ESTADO_PAGADO]
    generados = resumen[ESTADO_GENERADO]
    otros = resumen[ESTADO_OTRO]
    porcentaje_pagado = round((pagados / total) * 100) if total else 0
    total_cacheados = sum(1 for r in registros if r.get("desde_cache"))
    datos_json = _serializar_json_para_script(registros)

    corrida_previa = _obtener_corrida_previa(historial, numero_actualizacion)
    num_prev = corrida_previa.get("numero_actualizacion") if corrida_previa else None

    delta_pendientes = _render_delta(
        pendientes, corrida_previa.get("pendientes") if corrida_previa else None, num_prev, positivo_es_bueno=False
    )
    delta_pagados = _render_delta(
        pagados, corrida_previa.get("pagados") if corrida_previa else None, num_prev, positivo_es_bueno=True
    )
    delta_generados = _render_delta(
        generados, corrida_previa.get("generados") if corrida_previa else None, num_prev, positivo_es_bueno=True
    )
    delta_total = _render_delta(
        total, corrida_previa.get("total") if corrida_previa else None, num_prev, positivo_es_bueno=True
    )
    delta_otros = _render_delta(
        otros, corrida_previa.get("otros", 0) if corrida_previa else None, num_prev, positivo_es_bueno=False
    )

    programas = sorted({registro["programa"] for registro in registros if registro["programa"]})
    options_programa = "".join(
        f'<option value="{escape(programa)}">{escape(programa)}</option>'
        for programa in programas
    )
    condiciones_disponibles = sorted({registro["condicion"] for registro in registros if registro["condicion"]})
    options_condicion = "".join(
        f'<option value="{escape(condicion)}">{escape(condicion)}</option>'
        for condicion in condiciones_disponibles
    )

    tendencia_html = _construir_seccion_tendencia(historial)

    spark_pendientes = _sparkline_svg(historial, "pendientes", "var(--pendiente)")
    spark_pagados = _sparkline_svg(historial, "pagados", "var(--pagado)")
    spark_generados = _sparkline_svg(historial, "generados", "var(--generado)")
    spark_total = _sparkline_svg(historial, "total", "var(--otro)")
    spark_otros = _sparkline_svg(historial, "otros", "var(--revision)")

    alerta_revision_html = ""
    card_revision_html = ""
    chip_revision_html = ""
    leyenda_revision_html = ""
    if otros > 0:
        alerta_revision_html = f"""
        <div class="alert-banner" role="status">
          <div class="alert-banner-text">
            <strong>{otros} registro(s) requieren revisión</strong>
            <span>No coincidieron con ningún patrón del portal o tuvieron error de red; no se sumaron como pagados.</span>
          </div>
          <button type="button" class="alert-banner-btn" id="verErroresBtn">Ver en la tabla</button>
        </div>
        """
        card_revision_html = f"""
          <article class="stat revision stat-wide" data-stat-filter="{escape(ESTADO_OTRO)}" tabindex="0" role="button" aria-haspopup="dialog" title="Ver desglose por escuela/programa">
            <small>Error / Revisión</small>
            <strong>{otros}</strong>
            <span>Fallos de consulta o respuesta desconocida</span>
            {delta_otros}
            {spark_otros}
          </article>
        """
        chip_revision_html = f'<button class="filter-chip" data-filter="{escape(ESTADO_OTRO)}">Error / Revisión ({otros})</button>'
        leyenda_revision_html = f'<span><i class="swatch" style="background: var(--revision)"></i>{escape(ESTADO_OTRO)}</span>'

    cache_info_html = f" · {total_cacheados} desde caché" if total_cacheados else ""
    intervalo_segundos = max(10, int(intervalo_minutos) * 60)

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Dashboard de matrícula periodo {escape(periodo)}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;600;700&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">

  <style>
    /* ==========================================================================
       PALETA DE COLORES (variables CSS) - tema claro y oscuro completo
       ========================================================================== */
    :root {{
      --font-display: "Space Grotesk", "Segoe UI", Tahoma, sans-serif;
      --font-body: "Inter", "Segoe UI", Tahoma, Geneva, Verdana, sans-serif;
      --azul-unad: #003366;
      --azul-unad-oscuro: #001f3f;
      --azul-unad-claro: #0a5ca8;
      --naranja-unad: #F7941D;
      --naranja-unad-oscuro: #d97706;
      --amarillo-unad: #FFC72C;
      --bg: #f2f5f9;
      --bg-soft: #e9eff6;
      --panel: #ffffff;
      --surface-input: #fdfefe;
      --row-hover: #f7fafd;
      --row-border: #e7edf4;
      --disabled-bg: #e7edf4;
      --disabled-text: #7c8da4;
      --text: #172233;
      --muted: #5b6b80;
      --border: #c7d5e6;
      --shadow: 0 18px 40px rgba(0, 31, 63, 0.10);
      --pendiente: #F7941D;
      --pagado: #1E8449;
      --generado: #003366;
      --otro: #6b7a90;
      --revision: #c0392b;
      --revision-bg: #fdf2f2;
      --revision-border: #f5c2c0;
      --heading: var(--azul-unad-oscuro);
      --btn-outline-text: var(--azul-unad);
      --btn-outline-border: var(--azul-unad);
      --pie-center: #fbfcfe;
      --pie-slice-stroke: #fbfcfe;
      --delta-good-bg: rgba(30, 132, 73, 0.12);
      --delta-good-text: #17693a;
      --delta-warn-bg: rgba(217, 119, 6, 0.14);
      --delta-warn-text: #9a5100;
      --delta-flat-bg: rgba(107, 122, 144, 0.12);
      --delta-flat-text: #5b6b80;
      --cache-bg: rgba(10, 92, 168, 0.10);
      --cache-text: #0a5ca8;
    }}

    html[data-theme="dark"] {{
      --heading: #cfe0f5;
      --bg: #0d1420;
      --bg-soft: #131c2b;
      --panel: #161f2e;
      --surface-input: #0f1726;
      --row-hover: #1c283b;
      --row-border: #233046;
      --disabled-bg: #202c40;
      --disabled-text: #7b8ba4;
      --text: #e7edf5;
      --muted: #93a2b8;
      --border: #263349;
      --shadow: 0 18px 40px rgba(0, 0, 0, 0.45);
      --pendiente: #ffab4d;
      --pagado: #3ec77a;
      --generado: #5b9fe0;
      --otro: #8a99b0;
      --revision: #f07167;
      --revision-bg: rgba(240, 113, 103, 0.12);
      --revision-border: rgba(240, 113, 103, 0.35);
      --btn-outline-text: #8ec0f2;
      --btn-outline-border: #5b9fe0;
      --pie-center: #161f2e;
      --pie-slice-stroke: #161f2e;
      --delta-good-bg: rgba(62, 199, 122, 0.16);
      --delta-good-text: #6de2a1;
      --delta-warn-bg: rgba(255, 171, 77, 0.16);
      --delta-warn-text: #ffc27d;
      --delta-flat-bg: rgba(147, 162, 184, 0.14);
      --delta-flat-text: #a5b4c9;
      --cache-bg: rgba(91, 159, 224, 0.16);
      --cache-text: #8ec0f2;
    }}

    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding-top: 82px;
      font-family: var(--font-body);
      background:
        radial-gradient(circle at top left, rgba(0, 51, 102, 0.10), transparent 26%),
        radial-gradient(circle at top right, rgba(247, 148, 29, 0.12), transparent 22%),
        linear-gradient(180deg, #fbfcfe 0%, var(--bg) 58%, #eef2f8 100%);
      color: var(--text);
      transition: background 0.2s ease, color 0.2s ease;
    }}
    html[data-theme="dark"] body {{
      background:
        radial-gradient(circle at top left, rgba(10, 92, 168, 0.16), transparent 30%),
        radial-gradient(circle at top right, rgba(247, 148, 29, 0.08), transparent 26%),
        linear-gradient(180deg, #0b111b 0%, var(--bg) 60%, #0a0f18 100%);
    }}
    h1, h2, h3, .hero h1, .stat strong, .topbar-titles strong {{
      font-family: var(--font-display);
    }}
    .stat strong, .hero-metric-value, .pie-detail-value, .pie-detail-row-value, .modal-item-value {{
      font-variant-numeric: tabular-nums;
    }}
    .stat strong {{
      font-weight: 700;
    }}

    /* TOPBAR alineada con .shell */
    .topbar {{
      position: fixed;
      top: 0;
      left: 0;
      width: 100%;
      z-index: 100;
      background: linear-gradient(90deg, var(--azul-unad-oscuro), var(--azul-unad));
      border-bottom: 4px solid var(--naranja-unad);
      color: #ffffff;
      padding: 12px 0;
      box-shadow: 0 6px 20px rgba(0, 31, 63, 0.18);
    }}
    .topbar-inner {{
      width: min(1400px, calc(100% - 64px));
      margin: 0 auto;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      flex-wrap: wrap;
    }}
    .topbar-brand {{
      display: flex;
      align-items: center;
      gap: 12px;
    }}
    .topbar-logo {{
      height: 40px;
      width: auto;
      display: block;
      border-radius: 8px;
      background: #ffffff;
      padding: 6px 12px;
      object-fit: contain;
    }}
    .topbar-titles {{ line-height: 1.25; }}
    .topbar-titles strong {{
      display: block;
      font-size: 15px;
      letter-spacing: 0.02em;
    }}
    .topbar-titles span {{
      display: block;
      font-size: 12px;
      color: rgba(255, 255, 255, 0.78);
    }}
    .topbar-meta {{
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 8px;
      flex-wrap: wrap;
      margin-left: auto;
    }}
    .topbar-tag {{
      font-size: 11.5px;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      background: rgba(255, 255, 255, 0.12);
      border: 1px solid rgba(255, 255, 255, 0.25);
      border-radius: 999px;
      padding: 7px 13px;
    }}
    .topbar-update {{
      display: inline-flex;
      align-items: center;
      gap: 7px;
      font-size: 12px;
      font-weight: 600;
      color: rgba(255, 255, 255, 0.94);
      background: rgba(255, 255, 255, 0.08);
      border: 1px solid rgba(255, 255, 255, 0.2);
      border-radius: 999px;
      padding: 7px 13px;
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
    }}
    .update-dot {{
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: var(--naranja-unad);
      flex-shrink: 0;
    }}
    .update-dot.is-paused {{ background: #94a3b8; }}
    .topbar-actions {{
      display: flex;
      align-items: center;
      gap: 6px;
    }}
    .icon-btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 34px;
      height: 34px;
      border-radius: 999px;
      border: 1px solid rgba(255, 255, 255, 0.25);
      background: rgba(255, 255, 255, 0.08);
      color: #ffffff;
      cursor: pointer;
      transition: background 0.15s ease, transform 0.15s ease;
    }}
    .icon-btn:hover {{ background: rgba(255, 255, 255, 0.2); }}
    .icon-btn:active {{ transform: scale(0.94); }}
    .icon-btn.is-active {{
      background: rgba(247, 148, 29, 0.28);
      border-color: var(--naranja-unad);
    }}

    /* CONTENEDOR PRINCIPAL */
    .shell {{
      width: min(1400px, calc(100% - 64px));
      margin: 24px auto 40px;
    }}
    .dashboard-card {{
      background: var(--panel);
      border: 1.5px solid var(--border);
      border-top: 4px solid var(--azul-unad);
      border-radius: 24px;
      box-shadow: var(--shadow);
      padding: 32px;
      display: flex;
      flex-direction: column;
      gap: 26px;
    }}

    /* BANNER DE REVISION */
    .alert-banner {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      flex-wrap: wrap;
      padding: 12px 16px;
      border-radius: 14px;
      background: var(--revision-bg);
      border: 1px solid var(--revision-border);
      color: var(--text);
    }}
    .alert-banner-text {{
      display: flex;
      flex-direction: column;
      gap: 2px;
      font-size: 13px;
    }}
    .alert-banner-text strong {{ color: var(--revision); }}
    .alert-banner-text span {{ color: var(--muted); font-size: 12px; }}
    .alert-banner-btn {{
      border: 1px solid var(--revision);
      background: transparent;
      color: var(--revision);
      border-radius: 999px;
      padding: 7px 14px;
      font-weight: 700;
      font-size: 12px;
      cursor: pointer;
      white-space: nowrap;
      transition: background 0.15s ease, color 0.15s ease;
    }}
    .alert-banner-btn:hover {{
      background: var(--revision);
      color: #ffffff;
    }}

    /* RESUMEN Y HERO */
    .resumen-view {{
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 20px;
    }}
    .hero {{
      display: grid;
      grid-template-columns: 1fr auto;
      align-items: center;
      gap: 20px;
    }}
    .hero-text {{
      display: flex;
      flex-direction: column;
      align-items: flex-start;
      text-align: left;
    }}
    .eyebrow {{
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--naranja-unad-oscuro);
      font-weight: 700;
      font-size: 12px;
      margin-bottom: 10px;
    }}
    html[data-theme="dark"] .eyebrow {{ color: var(--pendiente); }}
    h1 {{
      margin: 0;
      font-size: clamp(22px, 2.6vw, 34px);
      line-height: 1.15;
      color: var(--heading);
    }}
    .sub {{
      color: var(--muted);
      font-size: 14.5px;
      margin-top: 10px;
      max-width: 100%;
    }}
    .grid {{ display: grid; gap: 20px; }}
    .hero-metric {{
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      text-align: center;
      background: linear-gradient(160deg, var(--azul-unad-oscuro), var(--azul-unad));
      color: #ffffff;
      border-radius: 20px;
      padding: 22px 30px;
      min-width: 184px;
      box-shadow: var(--shadow);
      border-bottom: 4px solid var(--naranja-unad);
    }}
    .hero-metric-value {{
      font-family: var(--font-display);
      font-size: 44px;
      font-weight: 700;
      line-height: 1;
    }}
    .hero-metric-label {{
      margin-top: 8px;
      font-size: 11.5px;
      line-height: 1.35;
      color: rgba(255, 255, 255, 0.86);
    }}

    /* OVERVIEW */
    .overview {{
      grid-template-columns: 1.05fr 0.85fr 1fr;
      align-items: start;
    }}
    .stats-column {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 9px;
      align-self: start;
    }}
    .stat {{
      background: var(--bg-soft);
      border: 1px solid var(--border);
      border-top: 3px solid currentColor;
      border-radius: 12px;
      padding: 10px 12px;
      position: relative;
      overflow: hidden;
      display: flex;
      flex-direction: column;
      justify-content: center;
      min-height: 0;
      cursor: pointer;
      transition: transform 0.18s ease, box-shadow 0.18s ease, outline-color 0.18s ease;
    }}
    .stat-wide {{ grid-column: 1 / -1; }}
    .stat::after {{
      content: "";
      position: absolute;
      inset: auto -20px -20px auto;
      width: 78px;
      height: 78px;
      border-radius: 50%;
      opacity: 0.09;
      background: currentColor;
      pointer-events: none;
    }}
    .stat:hover {{
      transform: translateY(-2px);
      box-shadow: 0 12px 24px rgba(0, 31, 63, 0.14);
    }}
    .stat:focus-visible {{
      outline: 2px solid var(--btn-outline-border);
      outline-offset: 2px;
    }}
    .stat.active {{
      background: var(--panel);
      outline: 2px solid currentColor;
      transform: translateY(-1px);
    }}
    .stat-sparkline {{
      position: absolute;
      left: 0;
      right: 0;
      bottom: 0;
      width: 100%;
      height: 22px;
      pointer-events: none;
    }}
    .stat small {{
      color: var(--muted);
      display: block;
      margin-bottom: 3px;
      font-size: 10px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      font-weight: 600;
    }}
    .stat strong {{
      font-size: 30px;
      line-height: 1;
      display: block;
      margin-bottom: 3px;
      color: var(--text);
      letter-spacing: -0.01em;
    }}
    .stat span {{
      color: var(--muted);
      font-size: 10.5px;
      line-height: 1.25;
      position: relative;
      z-index: 1;
    }}
    .stat-delta {{
      display: inline-block;
      align-self: flex-start;
      margin-top: 6px;
      padding: 2px 7px;
      border-radius: 999px;
      font-size: 10px;
      font-style: normal;
      font-weight: 700;
      font-variant-numeric: tabular-nums;
      position: relative;
      z-index: 1;
    }}
    .stat-delta.is-good {{ background: var(--delta-good-bg); color: var(--delta-good-text); }}
    .stat-delta.is-warn {{ background: var(--delta-warn-bg); color: var(--delta-warn-text); }}
    .stat-delta.is-flat {{ background: var(--delta-flat-bg); color: var(--delta-flat-text); }}

    .pendiente {{ color: var(--pendiente); }}
    .pagado {{ color: var(--pagado); }}
    .generado {{ color: var(--generado); }}
    .otro {{ color: var(--otro); }}
    .revision {{ color: var(--revision); }}

    /* GRAFICO DE TORTA */
    .chart-panel {{
      display: flex;
      flex-direction: column;
      padding-left: 18px;
      border-left: 1px solid var(--border);
    }}
    .chart-panel h2, .detail-panel h2, .overview-left h2, .tendencia-panel h2 {{
      margin: 0 0 4px;
      font-size: 15px;
      color: var(--heading);
    }}
    .chart-panel p, .detail-panel > p, .overview-left > p, .tendencia-panel p {{
      margin: 0 0 12px;
      font-size: 12px;
      color: var(--muted);
    }}
    .chart-box {{
      min-height: 170px;
      max-height: 220px;
      flex: 1 1 auto;
      min-width: 0;
      display: grid;
      place-items: center;
    }}
    .legend {{
      display: flex;
      gap: 10px 14px;
      flex-wrap: wrap;
      margin-top: 6px;
    }}
    .legend span {{
      display: inline-flex;
      gap: 7px;
      align-items: center;
      color: var(--muted);
      font-size: 12px;
    }}
    .swatch {{
      width: 11px;
      height: 11px;
      border-radius: 999px;
      display: inline-block;
      flex-shrink: 0;
    }}
    .pie-slice {{
      cursor: pointer;
      transition: opacity 0.15s ease, transform 0.15s ease, filter 0.15s ease;
      transform-origin: 145px 140px;
    }}
    .pie-slice:hover {{ opacity: 0.88; }}
    .pie-slice.is-active {{
      transform: scale(1.035);
      filter: drop-shadow(0 6px 10px rgba(0, 31, 63, 0.28));
    }}
    #pieCenterCircle {{ cursor: pointer; }}

    /* DETALLE DE LA SELECCION */
    .detail-panel {{
      display: flex;
      flex-direction: column;
      padding-left: 18px;
      border-left: 1px solid var(--border);
      min-height: 0;
    }}
    .pie-detail {{
      flex: 1;
      padding: 14px 16px;
      border-radius: 14px;
      background: var(--bg-soft);
      border: 1px solid var(--border);
      color: var(--muted);
      font-size: 12.5px;
      display: flex;
      flex-direction: column;
      gap: 10px;
      min-height: 210px;
      max-height: 360px;
      overflow-y: auto;
      text-align: left;
    }}
    .pie-detail:not(.has-selection) {{
      justify-content: center;
      align-items: center;
      text-align: center;
    }}
    .pie-detail-placeholder {{
      color: var(--muted);
      font-size: 13px;
      line-height: 1.4;
    }}
    .pie-detail-header {{
      display: flex;
      flex-direction: column;
      gap: 4px;
      padding-bottom: 10px;
      border-bottom: 1px dashed var(--border);
    }}
    .pie-detail-label {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
      font-weight: 700;
    }}
    .pie-detail-value {{
      font-size: 28px;
      font-weight: 800;
      line-height: 1;
      color: var(--text);
    }}
    .pie-detail-percent {{ font-size: 13px; color: var(--muted); }}
    .pie-detail-chips {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .pie-detail-chip {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 4px 10px;
      font-size: 11px;
      color: var(--muted);
    }}
    .pie-detail-chip strong {{ color: var(--text); }}
    .pie-detail-breakdown h3 {{
      margin: 0 0 8px;
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
    }}
    .pie-detail-row {{ margin-bottom: 8px; }}
    .pie-detail-row-top {{
      display: flex;
      justify-content: space-between;
      gap: 8px;
      font-size: 12px;
      color: var(--text);
      margin-bottom: 3px;
    }}
    .pie-detail-row-label {{
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}
    .pie-detail-row-value {{ font-weight: 700; flex-shrink: 0; }}
    .pie-detail-bar {{
      width: 100%;
      height: 5px;
      border-radius: 999px;
      background: var(--border);
      overflow: hidden;
    }}
    .pie-detail-bar span {{ display: block; height: 100%; border-radius: 999px; }}
    .pie-detail-more, .pie-detail-empty {{
      margin: 4px 0 0;
      font-size: 11.5px;
      color: var(--muted);
    }}
    .pie-detail-more {{ font-style: italic; }}
    .pie-detail-btn {{
      margin-top: auto;
      align-self: stretch;
      border: 1px solid var(--btn-outline-border);
      background: transparent;
      color: var(--btn-outline-text);
      font-weight: 700;
      font-size: 12px;
      border-radius: 10px;
      padding: 9px 12px;
      cursor: pointer;
      transition: background 0.15s ease, color 0.15s ease;
    }}
    .pie-detail-btn:hover {{
      background: var(--azul-unad);
      border-color: var(--azul-unad);
      color: #ffffff;
    }}

    /* TENDENCIA HISTORICA */
    .tendencia-panel {{
      background: var(--bg-soft);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 18px 20px;
    }}
    .tendencia-header {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 10px;
    }}
    .tendencia-header p {{ margin-bottom: 0; }}
    .tendencia-tooltip {{
      font-size: 12px;
      color: var(--muted);
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 6px 12px;
      min-height: 30px;
      display: inline-flex;
      align-items: center;
      font-variant-numeric: tabular-nums;
    }}
    .tendencia-chart-wrap {{ width: 100%; overflow-x: auto; }}
    .tendencia-hit {{ cursor: crosshair; }}
    .tendencia-axis-label {{ font-family: var(--font-body); font-variant-numeric: tabular-nums; }}
    .tendencia-legend {{
      display: flex;
      gap: 14px;
      font-size: 12px;
      color: var(--muted);
      margin-top: 8px;
      flex-wrap: wrap;
    }}
    .tendencia-swatch {{
      display: inline-block;
      width: 10px;
      height: 10px;
      border-radius: 3px;
      margin-right: 6px;
      vertical-align: middle;
    }}

    /* BOTON DESPLEGAR TABLA */
    .table-toggle {{
      display: flex;
      justify-content: center;
      margin-top: 16px;
    }}
    .table-toggle-btn {{
      display: inline-flex;
      align-items: center;
      gap: 10px;
      background: var(--panel);
      border: 1.5px solid var(--border);
      color: var(--heading);
      font-weight: 700;
      font-size: 13.5px;
      padding: 11px 22px;
      border-radius: 999px;
      cursor: pointer;
      box-shadow: var(--shadow);
      transition: transform 0.18s ease, box-shadow 0.18s ease, background 0.18s ease;
    }}
    .table-toggle-btn:hover {{
      transform: translateY(-2px);
      background: var(--bg-soft);
    }}
    .table-toggle-btn .chevron {{
      transition: transform 0.25s ease;
      flex-shrink: 0;
    }}
    .table-toggle-btn[aria-expanded="true"] .chevron {{ transform: rotate(180deg); }}

    /* TABLA INTERACTIVA */
    .table-section {{
      padding-top: 24px;
      border-top: 1px solid var(--border);
      animation: desplegarTabla 0.25s ease;
    }}
    .table-section.is-collapsed {{ display: none; }}
    @keyframes desplegarTabla {{
      from {{ opacity: 0; transform: translateY(-6px); }}
      to {{ opacity: 1; transform: translateY(0); }}
    }}
    .toolbar {{
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      align-items: center;
      margin-bottom: 14px;
    }}
    .search {{
      flex: 1;
      min-width: 220px;
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 11px 14px;
      background: var(--surface-input);
      color: var(--text);
      font-size: 14px;
    }}
    .select {{
      min-width: 200px;
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 11px 14px;
      background: var(--surface-input);
      color: var(--text);
      font-size: 14px;
    }}
    .search:focus, .select:focus {{
      outline: 2px solid var(--btn-outline-border);
      outline-offset: 1px;
    }}
    .toolbar-btn {{
      display: inline-flex;
      align-items: center;
      gap: 7px;
      padding: 11px 15px;
      border-radius: 12px;
      border: 1px solid var(--border);
      background: var(--bg-soft);
      color: var(--heading);
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
      transition: background 0.15s ease, border-color 0.15s ease;
    }}
    .toolbar-btn:hover {{
      background: var(--panel);
      border-color: var(--btn-outline-border);
    }}
    .toolbar-btn.is-ghost {{
      background: transparent;
      color: var(--muted);
    }}
    .toolbar-btn.is-ghost:hover {{ color: var(--heading); }}

    .filters-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 14px;
    }}
    .filters {{ display: flex; gap: 8px; flex-wrap: wrap; }}
    .filter-chip {{
      border: 1px solid var(--border);
      background: var(--bg-soft);
      color: var(--muted);
      padding: 8px 14px;
      border-radius: 999px;
      cursor: pointer;
      font-weight: 600;
      font-size: 12.5px;
      transition: background 0.15s ease, color 0.15s ease;
    }}
    .filter-chip:hover {{ color: var(--heading); }}
    .filter-chip.active {{
      background: var(--azul-unad);
      border-color: var(--azul-unad);
      color: #ffffff;
      box-shadow: 0 6px 16px rgba(0, 31, 63, 0.18);
    }}
    .table-summary {{
      color: var(--muted);
      font-size: 13px;
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
    }}
    .pagination {{
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      margin-top: 14px;
      flex-wrap: wrap;
    }}
    .pagination button {{
      min-width: 34px;
      height: 34px;
      padding: 0 10px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--panel);
      color: var(--text);
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      transition: background 0.15s ease, color 0.15s ease;
    }}
    .pagination button:hover {{ background: var(--bg-soft); }}
    .pagination button.active {{
      background: var(--azul-unad);
      border-color: var(--azul-unad);
      color: #ffffff;
    }}
    .pagination button:disabled {{ opacity: 0.4; cursor: not-allowed; }}

    .table-wrap {{
      overflow: auto;
      border: 1px solid var(--border);
      border-radius: 16px;
      background: var(--panel);
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      min-width: 1060px;
      table-layout: fixed;
      background: var(--panel);
    }}
    th, td {{
      padding: 13px 15px;
      text-align: left;
      border-bottom: 1px solid var(--row-border);
      vertical-align: middle;
    }}
    td.cell-truncate {{
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    th {{
      font-size: 11.5px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--heading);
      background: var(--bg-soft);
      position: sticky;
      top: 0;
      z-index: 2;
    }}
    th.sortable {{
      cursor: pointer;
      user-select: none;
      transition: background 0.15s ease;
    }}
    th.sortable:hover {{ background: var(--border); }}
    .sort-indicator {{
      display: inline-block;
      margin-left: 4px;
      font-size: 10px;
      opacity: 0.45;
    }}
    th.is-sorted .sort-indicator {{ opacity: 1; color: var(--naranja-unad-oscuro); }}
    html[data-theme="dark"] th.is-sorted .sort-indicator {{ color: var(--pendiente); }}
    tr:hover td {{ background: var(--row-hover); }}

    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      border-radius: 6px;
      padding: 7px 11px;
      font-weight: 700;
      font-size: 12.5px;
      color: #ffffff;
      max-width: 100%;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}
    .badge.pendiente {{ background: var(--pendiente); color: var(--azul-unad-oscuro); }}
    .badge.pagado {{ background: var(--pagado); }}
    .badge.generado {{ background: var(--generado); }}
    .badge.otro {{ background: var(--revision); }}
    .badge-cache {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 7px 11px;
      border-radius: 6px;
      font-size: 12px;
      font-weight: 600;
      background: var(--cache-bg);
      color: var(--cache-text);
      white-space: nowrap;
    }}

    .btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 9px 13px;
      border-radius: 6px;
      text-decoration: none;
      font-weight: 700;
      font-size: 12.5px;
      border: 1px solid transparent;
      white-space: nowrap;
      transition: transform 0.18s ease, opacity 0.18s ease;
    }}
    .btn:hover {{ transform: translateY(-1px); }}
    .btn.primary {{
      background: linear-gradient(135deg, var(--naranja-unad), var(--naranja-unad-oscuro));
      color: #ffffff;
    }}
    .btn.disabled {{
      background: var(--disabled-bg);
      color: var(--disabled-text);
      cursor: not-allowed;
      pointer-events: none;
    }}
    .hidden {{ display: none !important; }}
    .muted {{ color: var(--muted); }}
    .table-empty-row td {{
      text-align: center;
      padding: 28px 16px;
      color: var(--muted);
      font-size: 13.5px;
    }}

    /* FOOTER */
    .site-footer {{
      width: min(1400px, calc(100% - 64px));
      margin: 0 auto 32px;
      text-align: center;
      color: var(--muted);
      font-size: 13px;
      padding-top: 18px;
      border-top: 1px solid var(--border);
    }}
    .site-footer p {{ margin: 0; }}

    /* MODAL */
    .modal-overlay {{
      position: fixed;
      inset: 0;
      z-index: 1000;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 20px;
      background: rgba(0, 31, 63, 0.58);
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.22s ease;
    }}
    .modal-overlay.is-open {{ opacity: 1; pointer-events: auto; }}
    .modal-box {{
      width: min(760px, 94vw);
      max-height: 88vh;
      display: flex;
      flex-direction: column;
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 20px;
      box-shadow: var(--shadow);
      overflow: hidden;
      transform: translateY(18px) scale(0.96);
      opacity: 0;
      transition: transform 0.24s ease, opacity 0.24s ease;
    }}
    .modal-overlay.is-open .modal-box {{ transform: translateY(0) scale(1); opacity: 1; }}
    .modal-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 16px 22px;
      background: linear-gradient(90deg, var(--azul-unad-oscuro), var(--azul-unad));
      color: #ffffff;
      flex-shrink: 0;
    }}
    .modal-header h3 {{ margin: 0; font-size: 16px; line-height: 1.3; }}
    .modal-close {{
      flex-shrink: 0;
      width: 32px;
      height: 32px;
      display: grid;
      place-items: center;
      border: 0;
      border-radius: 10px;
      background: rgba(255, 255, 255, 0.14);
      color: #ffffff;
      font-size: 20px;
      line-height: 1;
      cursor: pointer;
      transition: background 0.15s ease, transform 0.15s ease;
    }}
    .modal-close:hover {{ background: rgba(255, 255, 255, 0.26); transform: scale(1.05); }}
    .modal-body {{
      padding: 16px 22px;
      overflow-y: auto;
      flex: 1 1 auto;
      min-height: 0;
    }}
    .modal-body p {{ margin: 0 0 12px; color: var(--muted); font-size: 13px; }}
    .modal-condition-filter {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 14px;
    }}
    .modal-chip {{
      border: 1px solid var(--border);
      background: var(--bg-soft);
      color: var(--muted);
      padding: 7px 14px;
      border-radius: 999px;
      cursor: pointer;
      font-weight: 600;
      font-size: 12px;
    }}
    .modal-chip:hover {{ color: var(--heading); }}
    .modal-chip.active {{
      background: var(--azul-unad);
      border-color: var(--azul-unad);
      color: #ffffff;
    }}
    .modal-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
      gap: 10px;
    }}
    .modal-item {{
      background: var(--bg-soft);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px 14px;
      display: flex;
      flex-direction: column;
      gap: 4px;
      min-width: 0;
    }}
    .modal-item-clickable {{
      cursor: pointer;
      transition: transform 0.15s ease, box-shadow 0.15s ease, border-color 0.15s ease;
    }}
    .modal-item-clickable:hover, .modal-item-clickable:focus-visible {{
      transform: translateY(-2px);
      border-color: var(--btn-outline-border);
      box-shadow: 0 8px 16px rgba(0, 31, 63, 0.12);
      outline: none;
    }}
    .modal-item-label {{
      font-size: 12px;
      color: var(--muted);
      line-height: 1.3;
      overflow-wrap: break-word;
    }}
    .modal-item-value {{
      font-size: 22px;
      font-weight: 800;
      color: var(--heading);
      line-height: 1;
    }}
    .modal-empty {{ color: var(--muted); font-size: 14px; padding: 12px 2px; }}
    .modal-footer {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 14px 22px;
      border-top: 1px solid var(--border);
      background: var(--bg-soft);
      flex-shrink: 0;
    }}
    .modal-footer span {{
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted);
      font-weight: 700;
    }}
    .modal-footer strong {{ font-size: 22px; color: var(--heading); }}

    /* RESPONSIVE */
    @media (max-width: 980px) {{
      .hero, .overview {{ grid-template-columns: 1fr; }}
      .shell, .topbar-inner, .site-footer {{ width: min(100% - 24px, 1400px); }}
      .dashboard-card {{ padding: 20px; gap: 20px; }}
      .chart-panel, .detail-panel {{
        border-left: none;
        border-top: 1px solid var(--border);
        padding-left: 0;
        padding-top: 18px;
      }}
      .hero-text {{ align-items: center; text-align: center; }}
      .hero-metric {{ width: 100%; }}
    }}
    @media (max-width: 680px) {{
      .topbar {{ position: static; }}
      body {{ padding-top: 0; }}
      .topbar-inner {{ flex-direction: column; align-items: flex-start; }}
      .topbar-meta {{ margin-left: 0; justify-content: flex-start; width: 100%; }}
      .modal-overlay {{ padding: 0; align-items: flex-end; }}
      .modal-box {{ width: 100%; max-height: 92vh; border-radius: 20px 20px 0 0; }}
      .modal-grid {{ grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); }}
      .search, .select, .toolbar-btn {{ width: 100%; min-width: 0; }}
    }}

    /* IMPRESION / EXPORTAR A PDF (fuerza modo claro) */
    @media print {{
      :root, html[data-theme="dark"] {{
        --bg: #ffffff;
        --bg-soft: #f4f6f9;
        --panel: #ffffff;
        --text: #172233;
        --muted: #4b5563;
        --border: #d1d5db;
        --heading: #001f3f;
      }}
      .topbar, .table-toggle, .toolbar, .filters-row, .pagination,
      .chart-panel, .detail-panel, .icon-btn, .alert-banner-btn, .tendencia-tooltip {{
        display: none !important;
      }}
      body {{ padding-top: 0; background: #ffffff !important; color: #172233 !important; }}
      .shell, .site-footer {{ width: 100%; margin: 0; }}
      .dashboard-card {{ box-shadow: none; border: none; padding: 0; }}
      .table-section.is-collapsed {{ display: block !important; }}
      .table-wrap {{ max-height: none !important; overflow: visible !important; border: none; }}
      table {{ min-width: 0; font-size: 11px; }}
      tr, .stat, .tendencia-panel {{ break-inside: avoid; }}
    }}
  </style>
</head>
<body>
  <div class="topbar">
    <div class="topbar-inner">
      <div class="topbar-brand">
        <img class="topbar-logo" src="https://upload.wikimedia.org/wikipedia/commons/e/e1/Logo_unad_color.png" alt="Logo UNAD" onerror="this.onerror=null;this.src='{LOGO_FALLBACK_DATA_URI}';">
        <div class="topbar-titles">
          <strong>Universidad Nacional Abierta y a Distancia</strong>
          <span>Sistema de seguimiento de matrícula</span>
        </div>
      </div>
      <div class="topbar-meta">
        <span class="topbar-tag">Periodo {escape(periodo)}</span>
        <span class="topbar-update" title="Última generación del archivo HTML">
          <i class="update-dot" id="refreshDot" aria-hidden="true"></i>
          #{numero_actualizacion} · {fecha_actualizacion.strftime("%Y-%m-%d %H:%M:%S")}
        </span>
        <span class="topbar-update" id="countdownBadge" title="Tiempo restante para recargar el dashboard">
          Recarga en --:--
        </span>
        <div class="topbar-actions">
          <button type="button" id="pauseRefreshBtn" class="icon-btn" title="Pausar o reanudar recarga automática" aria-label="Pausar recarga automática" aria-pressed="false">
            <svg id="pauseIcon" width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M8 5h3v14H8zM13 5h3v14h-3z" fill="currentColor"/></svg>
          </button>
          <button type="button" id="reloadNowBtn" class="icon-btn" title="Recargar ahora" aria-label="Recargar ahora">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.34-5.66M20 4v4h-4" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </button>
          <button type="button" id="themeToggleBtn" class="icon-btn" title="Cambiar entre tema claro y oscuro" aria-label="Cambiar tema">
            <svg id="themeIcon" width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36A5.5 5.5 0 0 1 12 3Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
          </button>
          <button type="button" id="printBtn" class="icon-btn" title="Imprimir o guardar como PDF" aria-label="Imprimir">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M6 9V3h12v6M6 18H4a1 1 0 0 1-1-1v-5a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1h-2M6 14h12v7H6v-7Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
          </button>
        </div>
      </div>
    </div>
  </div>

  <div class="shell">
    <div class="dashboard-card">
      <section class="resumen-view">
        <section class="hero">
          <div class="hero-text">
            <div class="eyebrow">Seguimiento de facturación 3.0</div>
            <h1>Dashboard de estudiantes del periodo {escape(periodo)}</h1>
            <p class="sub">
              Vista ejecutiva con actualización automática del estado de facturas, pagos y pendientes.
              El archivo se regenera cada {intervalo_minutos} minuto(s) cuando corre el script{cache_info_html}.
            </p>
          </div>
          <div class="hero-metric" aria-label="Porcentaje de estudiantes que ya pagaron">
            <span class="hero-metric-value">{porcentaje_pagado}%</span>
            <span class="hero-metric-label">de {total} estudiantes<br>ya pagaron matrícula</span>
          </div>
        </section>

        {alerta_revision_html}

        <section class="grid overview">
          <div class="overview-left">
            <h2>Indicadores generales</h2>
            <p>Resumen del estado de facturación de los estudiantes evaluados.</p>
            <div class="stats-column">
              <article class="stat pendiente" data-stat-filter="{escape(ESTADO_PENDIENTE)}" tabindex="0" role="button" aria-haspopup="dialog" title="Ver desglose por escuela/programa">
                <small>Pendientes</small>
                <strong>{pendientes}</strong>
                <span>Estudiantes sin datos generados</span>
                {delta_pendientes}
                {spark_pendientes}
              </article>
              <article class="stat pagado" data-stat-filter="{escape(ESTADO_PAGADO)}" tabindex="0" role="button" aria-haspopup="dialog" title="Ver desglose por escuela/programa">
                <small>Pagados</small>
                <strong>{pagados}</strong>
                <span>Facturas pagadas</span>
                {delta_pagados}
                {spark_pagados}
              </article>
              <article class="stat generado" data-stat-filter="{escape(ESTADO_GENERADO)}" tabindex="0" role="button" aria-haspopup="dialog" title="Ver desglose por escuela/programa">
                <small>Generaron recibo</small>
                <strong>{generados}</strong>
                <span>Facturas encontradas</span>
                {delta_generados}
                {spark_generados}
              </article>
              <article class="stat otro" data-stat-filter="todos" tabindex="0" role="button" aria-haspopup="dialog" title="Ver desglose por escuela/programa">
                <small>Total evaluado</small>
                <strong>{total}</strong>
                <span>Registros procesados en esta ejecución</span>
                {delta_total}
                {spark_total}
              </article>
              {card_revision_html}
            </div>

            <div class="table-toggle">
              <button type="button" id="toggleTableBtn" class="table-toggle-btn" aria-expanded="false" aria-controls="tableSection">
                <span id="toggleTableLabel">Ver lista interactiva de estudiantes</span>
                <svg class="chevron" width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                  <path d="M4 6l4 4 4-4" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></path>
                </svg>
              </button>
            </div>
          </div>

          <article class="chart-panel">
            <h2>Distribución general</h2>
            <p>Gráfico de torta por estado. Toca una porción para ver el detalle.</p>
            <div class="chart-box">
              <svg id="pieChart" viewBox="0 0 290 280" width="100%" height="100%" aria-label="Gráfico de torta interactivo"></svg>
            </div>
            <div class="legend">
              <span><i class="swatch" style="background: var(--pendiente)"></i>{escape(ESTADO_PENDIENTE)}</span>
              <span><i class="swatch" style="background: var(--pagado)"></i>{escape(ESTADO_PAGADO)}</span>
              <span><i class="swatch" style="background: var(--generado)"></i>{escape(ESTADO_GENERADO)}</span>
              {leyenda_revision_html}
            </div>
          </article>

          <article class="detail-panel">
            <h2>Detalle de la selección</h2>
            <p>Toca una porción del gráfico de torta para ver aquí su información completa.</p>
            <div id="pieDetail" class="pie-detail"><span class="pie-detail-placeholder">Toca una porción de la torta para ver el detalle de ese estado.</span></div>
          </article>
        </section>
      </section>

      {tendencia_html}

      <section class="table-section is-collapsed" id="tableSection">
        <div class="toolbar">
          <input id="searchInput" class="search" type="search" placeholder="Buscar por documento, estudiante o estado...">
          <select id="programFilter" class="select" aria-label="Filtrar por programa">
            <option value="todos">Todos los programas</option>
            {options_programa}
          </select>
          <select id="conditionFilter" class="select" aria-label="Filtrar por condición">
            <option value="todos">Todas las condiciones</option>
            {options_condicion}
          </select>
          <button type="button" id="clearFiltersBtn" class="toolbar-btn is-ghost hidden">Limpiar filtros</button>
          <button type="button" id="exportCsvBtn" class="toolbar-btn" title="Descargar la vista filtrada actual en formato CSV">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3v12m0 0l4-4m-4 4l-4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
            Exportar CSV
          </button>
        </div>

        <div class="filters-row">
          <div id="filters" class="filters">
            <button class="filter-chip active" data-filter="todos">Todos ({total})</button>
            <button class="filter-chip" data-filter="{escape(ESTADO_PENDIENTE)}">Pendientes ({pendientes})</button>
            <button class="filter-chip" data-filter="{escape(ESTADO_PAGADO)}">Pagados ({pagados})</button>
            <button class="filter-chip" data-filter="{escape(ESTADO_GENERADO)}">Generaron recibo ({generados})</button>
            {chip_revision_html}
          </div>
          <div id="tableSummary" class="table-summary"></div>
        </div>

        <div class="table-wrap">
          <table>
            <colgroup>
              <col style="width: 118px">
              <col style="width: 265px">
              <col style="width: 145px">
              <col style="width: 112px">
              <col style="width: 175px">
              <col style="width: 130px">
              <col style="width: 130px">
            </colgroup>
            <thead>
              <tr>
                <th class="sortable" data-sort="documento" aria-sort="none">Documento<span class="sort-indicator">⇅</span></th>
                <th class="sortable" data-sort="nombre" aria-sort="none">Estudiante<span class="sort-indicator">⇅</span></th>
                <th class="sortable" data-sort="programa" aria-sort="none">Programa<span class="sort-indicator">⇅</span></th>
                <th class="sortable" data-sort="condicion" aria-sort="none">Condición<span class="sort-indicator">⇅</span></th>
                <th class="sortable" data-sort="estado" aria-sort="none">Estado<span class="sort-indicator">⇅</span></th>
                <th>Consulta</th>
                <th>Gestión</th>
              </tr>
            </thead>
            <tbody id="studentsBody"></tbody>
          </table>
        </div>
        <div id="pagination" class="pagination"></div>
      </section>
    </div>
  </div>

  <footer class="site-footer">
    <p>Universidad Nacional Abierta y a Distancia UNAD de Colombia — © Copyright UNAD 2026</p>
  </footer>

  <div id="statModal" class="modal-overlay hidden" aria-hidden="true">
    <div class="modal-box" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
      <div class="modal-header">
        <h3 id="modalTitle">Desglose por escuela/programa</h3>
        <button type="button" id="modalClose" class="modal-close" aria-label="Cerrar">&times;</button>
      </div>
      <div class="modal-body">
        <p id="modalSubtitle"></p>
        <div id="modalConditionFilter" class="modal-condition-filter" role="group" aria-label="Filtrar por condición"></div>
        <div id="modalGrid" class="modal-grid"></div>
      </div>
      <div class="modal-footer">
        <span>Total General</span>
        <strong id="modalTotal">0</strong>
      </div>
    </div>
  </div>

  <script>
    // ==========================================================================
    // HELPERS DE SEGURIDAD Y FORMATO
    // ==========================================================================
    function escapeHtml(valor) {{
      return String(valor ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }}

    function esUrlSegura(url) {{
      if (typeof url !== "string") return false;
      const limpia = url.trim();
      if (!limpia) return false;
      try {{
        const parsed = new URL(limpia);
        return parsed.protocol === "https:" || parsed.protocol === "http:";
      }} catch (_e) {{
        return false;
      }}
    }}

    function escaparCeldaCsv(valor) {{
      let texto = String(valor ?? "");
      if (/^[=+\\-@\\t\\r]/.test(texto)) {{
        texto = "'" + texto;
      }}
      if (/[",;\\n\\r]/.test(texto)) {{
        return '"' + texto.replace(/"/g, '""') + '"';
      }}
      return texto;
    }}

    // ==========================================================================
    // TEMA CLARO/OSCURO + IMPRIMIR
    // ==========================================================================
    const themeIconEl = document.getElementById("themeIcon");
    function actualizarIconoTema() {{
      const esOscuro = document.documentElement.getAttribute("data-theme") === "dark";
      themeIconEl.innerHTML = esOscuro
        ? '<circle cx="12" cy="12" r="4" stroke="currentColor" stroke-width="1.8"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
        : '<path d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36A5.5 5.5 0 0 1 12 3Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>';
    }}

    (function inicializarTema() {{
      const guardado = localStorage.getItem("unad-dashboard-theme");
      const prefiereOscuro = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
      const inicial = guardado || (prefiereOscuro ? "dark" : "light");
      if (inicial === "dark") document.documentElement.setAttribute("data-theme", "dark");
      actualizarIconoTema();
    }})();

    document.getElementById("themeToggleBtn").addEventListener("click", () => {{
      const esOscuro = document.documentElement.getAttribute("data-theme") === "dark";
      if (esOscuro) {{
        document.documentElement.removeAttribute("data-theme");
        localStorage.setItem("unad-dashboard-theme", "light");
      }} else {{
        document.documentElement.setAttribute("data-theme", "dark");
        localStorage.setItem("unad-dashboard-theme", "dark");
      }}
      actualizarIconoTema();
    }});

    document.getElementById("printBtn").addEventListener("click", () => window.print());

    // ==========================================================================
    // DATOS INICIALES
    // ==========================================================================
    const PERIODO_ACTUAL = {json.dumps(periodo, ensure_ascii=False)};
    const STORAGE_KEY_ESTADO = `unad-dashboard-state-${{PERIODO_ACTUAL}}`;
    const INTERVALO_RECARGA_SEG = {intervalo_segundos};

    const ESTADO_PENDIENTE = {json.dumps(ESTADO_PENDIENTE, ensure_ascii=False)};
    const ESTADO_PAGADO = {json.dumps(ESTADO_PAGADO, ensure_ascii=False)};
    const ESTADO_GENERADO = {json.dumps(ESTADO_GENERADO, ensure_ascii=False)};
    const ESTADO_OTRO = {json.dumps(ESTADO_OTRO, ensure_ascii=False)};

    const registros = {datos_json};
    const summary = {{
      pendientes: {pendientes},
      pagados: {pagados},
      generados: {generados},
      otros: {otros}
    }};

    const colorMap = {{
      [ESTADO_PENDIENTE]: "var(--pendiente)",
      [ESTADO_PAGADO]: "var(--pagado)",
      [ESTADO_GENERADO]: "var(--generado)",
      [ESTADO_OTRO]: "var(--revision)"
    }};

    // --- Referencias del DOM ---
    const body = document.getElementById("studentsBody");
    const searchInput = document.getElementById("searchInput");
    const programFilter = document.getElementById("programFilter");
    const conditionFilter = document.getElementById("conditionFilter");
    const clearFiltersBtn = document.getElementById("clearFiltersBtn");
    const exportCsvBtn = document.getElementById("exportCsvBtn");
    const filterButtons = Array.from(document.querySelectorAll(".filter-chip"));
    const statCards = Array.from(document.querySelectorAll(".stat[data-stat-filter]"));
    const sortHeaders = Array.from(document.querySelectorAll("th.sortable"));
    const tableSummary = document.getElementById("tableSummary");
    const tableSection = document.getElementById("tableSection");
    const toggleTableBtn = document.getElementById("toggleTableBtn");
    const toggleTableLabel = document.getElementById("toggleTableLabel");
    const paginationEl = document.getElementById("pagination");
    const verErroresBtn = document.getElementById("verErroresBtn");

    // --- Estado interactivo (persistido en sessionStorage) ---
    let activeFilter = "todos";
    let activeProgram = "todos";
    let activeCondition = "todos";
    let sortCol = null;
    let sortDir = "asc";
    let paginaActual = 1;
    const TAMANO_PAGINA = 50;

    function guardarEstadoUI() {{
      try {{
        const payload = {{
          activeFilter,
          activeProgram,
          activeCondition,
          searchTerm: searchInput.value,
          sortCol,
          sortDir,
          paginaActual,
          tableExpanded: !tableSection.classList.contains("is-collapsed"),
          refreshPaused
        }};
        sessionStorage.setItem(STORAGE_KEY_ESTADO, JSON.stringify(payload));
      }} catch (_e) {{
        // Ignorar si sessionStorage no esta disponible.
      }}
    }}

    function cargarEstadoUI() {{
      try {{
        const raw = sessionStorage.getItem(STORAGE_KEY_ESTADO);
        if (!raw) return null;
        return JSON.parse(raw);
      }} catch (_e) {{
        return null;
      }}
    }}

    // ==========================================================================
    // RECARGA AUTOMATICA CON CUENTA REGRESIVA (conserva filtros)
    // ==========================================================================
    const countdownBadge = document.getElementById("countdownBadge");
    const pauseRefreshBtn = document.getElementById("pauseRefreshBtn");
    const pauseIcon = document.getElementById("pauseIcon");
    const reloadNowBtn = document.getElementById("reloadNowBtn");
    const refreshDot = document.getElementById("refreshDot");

    let segundosRestantes = INTERVALO_RECARGA_SEG;
    let refreshPaused = false;

    function formatearCuenta(seg) {{
      const s = Math.max(0, seg);
      const min = Math.floor(s / 60);
      const rem = s % 60;
      return `${{String(min).padStart(2, "0")}}:${{String(rem).padStart(2, "0")}}`;
    }}

    function renderizarCuentaRegresiva() {{
      if (refreshPaused) {{
        countdownBadge.textContent = "Recarga pausada";
        refreshDot.classList.add("is-paused");
        pauseRefreshBtn.classList.add("is-active");
        pauseRefreshBtn.setAttribute("aria-pressed", "true");
        pauseIcon.innerHTML = '<path d="M8 5l11 7-11 7V5z" fill="currentColor"/>';
      }} else {{
        countdownBadge.textContent = `Recarga en ${{formatearCuenta(segundosRestantes)}}`;
        refreshDot.classList.remove("is-paused");
        pauseRefreshBtn.classList.remove("is-active");
        pauseRefreshBtn.setAttribute("aria-pressed", "false");
        pauseIcon.innerHTML = '<path d="M8 5h3v14H8zM13 5h3v14h-3z" fill="currentColor"/>';
      }}
    }}

    pauseRefreshBtn.addEventListener("click", () => {{
      refreshPaused = !refreshPaused;
      renderizarCuentaRegresiva();
      guardarEstadoUI();
    }});

    reloadNowBtn.addEventListener("click", () => {{
      guardarEstadoUI();
      window.location.reload();
    }});

    setInterval(() => {{
      if (refreshPaused) return;
      segundosRestantes -= 1;
      if (segundosRestantes <= 0) {{
        guardarEstadoUI();
        window.location.reload();
        return;
      }}
      renderizarCuentaRegresiva();
    }}, 1000);

    // ==========================================================================
    // TOOLTIP INTERACTIVO EN GRAFICO DE TENDENCIA
    // ==========================================================================
    const tendenciaChartEl = document.getElementById("tendenciaChart");
    const tendenciaTooltipEl = document.getElementById("tendenciaTooltip");
    if (tendenciaChartEl && tendenciaTooltipEl) {{
      const mensajeDefault = tendenciaTooltipEl.textContent;
      tendenciaChartEl.addEventListener("mousemove", (event) => {{
        const hit = event.target.closest(".tendencia-hit");
        if (!hit) return;
        const otrosTxt = Number(hit.dataset.otros) > 0 ? ` · Revisión: ${{hit.dataset.otros}}` : "";
        tendenciaTooltipEl.textContent =
          `#${{hit.dataset.num}} · ${{hit.dataset.fecha}} — Pagados: ${{hit.dataset.pagados}} · Recibo: ${{hit.dataset.generados}} · Pendientes: ${{hit.dataset.pendientes}}${{otrosTxt}}`;
      }});
      tendenciaChartEl.addEventListener("mouseleave", () => {{
        tendenciaTooltipEl.textContent = mensajeDefault;
      }});
    }}

    // ==========================================================================
    // MOSTRAR / OCULTAR LA TABLA INTERACTIVA
    // ==========================================================================
    function mostrarTablaInteractiva() {{
      tableSection.classList.remove("is-collapsed");
      toggleTableBtn.setAttribute("aria-expanded", "true");
      toggleTableLabel.textContent = "Ocultar lista interactiva de estudiantes";
      guardarEstadoUI();
    }}

    function ocultarTablaInteractiva() {{
      tableSection.classList.add("is-collapsed");
      toggleTableBtn.setAttribute("aria-expanded", "false");
      toggleTableLabel.textContent = "Ver lista interactiva de estudiantes";
      guardarEstadoUI();
    }}

    toggleTableBtn.addEventListener("click", () => {{
      if (tableSection.classList.contains("is-collapsed")) {{
        mostrarTablaInteractiva();
        tableSection.scrollIntoView({{ behavior: "smooth", block: "start" }});
      }} else {{
        ocultarTablaInteractiva();
      }}
    }});

    if (verErroresBtn) {{
      verErroresBtn.addEventListener("click", () => {{
        setActiveFilter(ESTADO_OTRO);
        mostrarTablaInteractiva();
        tableSection.scrollIntoView({{ behavior: "smooth", block: "start" }});
      }});
    }}

    // ==========================================================================
    // FILTRADO, ORDENAMIENTO Y RENDER DE LA TABLA
    // ==========================================================================
    function estadoAgrupado(estado) {{
      if (estado === ESTADO_PENDIENTE || estado === ESTADO_PAGADO || estado === ESTADO_GENERADO) {{
        return estado;
      }}
      return ESTADO_OTRO;
    }}

    function actualizarBotonLimpiar() {{
      const hayFiltros =
        activeFilter !== "todos" ||
        activeProgram !== "todos" ||
        activeCondition !== "todos" ||
        searchInput.value.trim() !== "";
      clearFiltersBtn.classList.toggle("hidden", !hayFiltros);
    }}

    function filtrarRegistros() {{
      const term = searchInput.value.trim().toLowerCase();
      const filtrados = registros.filter((registro) => {{
        const coincideBusqueda =
          !term ||
          String(registro.documento || "").toLowerCase().includes(term) ||
          String(registro.nombre || "").toLowerCase().includes(term) ||
          String(registro.estado || "").toLowerCase().includes(term);

        if (!coincideBusqueda) return false;
        if (activeProgram !== "todos" && (registro.programa || "") !== activeProgram) return false;
        if (activeCondition !== "todos" && (registro.condicion || "") !== activeCondition) return false;
        if (activeFilter === "todos") return true;
        return estadoAgrupado(registro.estado) === activeFilter;
      }});

      if (!sortCol) return filtrados;

      const factor = sortDir === "asc" ? 1 : -1;
      return filtrados.slice().sort((a, b) => {{
        const va = String(a[sortCol] || "").trim();
        const vb = String(b[sortCol] || "").trim();
        return va.localeCompare(vb, "es", {{ numeric: true, sensitivity: "base" }}) * factor;
      }});
    }}

    function actualizarCabecerasOrden() {{
      sortHeaders.forEach((th) => {{
        const col = th.dataset.sort;
        const indicador = th.querySelector(".sort-indicator");
        if (col === sortCol) {{
          th.classList.add("is-sorted");
          th.setAttribute("aria-sort", sortDir === "asc" ? "ascending" : "descending");
          if (indicador) indicador.textContent = sortDir === "asc" ? "↑" : "↓";
        }} else {{
          th.classList.remove("is-sorted");
          th.setAttribute("aria-sort", "none");
          if (indicador) indicador.textContent = "⇅";
        }}
      }});
    }}

    sortHeaders.forEach((th) => {{
      th.addEventListener("click", () => {{
        const col = th.dataset.sort;
        if (sortCol === col) {{
          sortDir = sortDir === "asc" ? "desc" : "asc";
        }} else {{
          sortCol = col;
          sortDir = "asc";
        }}
        actualizarCabecerasOrden();
        renderTable(true);
      }});
    }});

    function badgeClass(estadoVisual) {{
      if (estadoVisual === "pendiente") return "pendiente";
      if (estadoVisual === "pagado") return "pagado";
      if (estadoVisual === "generado") return "generado";
      return "otro";
    }}

    function cambiarPagina(pagina) {{
      paginaActual = pagina;
      renderTable(false);
    }}

    function renderTable(reiniciarPagina = true) {{
      actualizarBotonLimpiar();
      const items = filtrarRegistros();
      const totalPaginas = Math.max(1, Math.ceil(items.length / TAMANO_PAGINA));
      if (reiniciarPagina) paginaActual = 1;
      if (paginaActual > totalPaginas) paginaActual = totalPaginas;

      const inicio = (paginaActual - 1) * TAMANO_PAGINA;
      const itemsPagina = items.slice(inicio, inicio + TAMANO_PAGINA);

      if (itemsPagina.length === 0) {{
        body.innerHTML = '<tr class="table-empty-row"><td colspan="7">Ningún estudiante coincide con los filtros actuales.</td></tr>';
      }} else {{
        body.innerHTML = itemsPagina.map((registro) => {{
          const doc = escapeHtml(registro.documento || "");
          const nombre = escapeHtml(registro.nombre || "");
          const programa = escapeHtml(registro.programa || "");
          const condicion = escapeHtml(registro.condicion || "");
          const estado = escapeHtml(registro.estado || "");

          const urlConsultaSegura = esUrlSegura(registro.url_consulta);
          let consultaHtml = '<span class="muted">Sin consulta</span>';
          if (registro.desde_cache) {{
            consultaHtml = '<span class="badge-cache" title="Estado reutilizado desde caché local">Desde caché</span>';
          }} else if (urlConsultaSegura) {{
            consultaHtml = `<a class="btn primary" href="${{escapeHtml(registro.url_consulta)}}" target="_blank" rel="noopener noreferrer">Ver consulta</a>`;
          }}

          const puedeGestionar = registro.estado === ESTADO_PENDIENTE && esUrlSegura(registro.url_gestionar);
          const gestionHtml = puedeGestionar
            ? `<a class="btn primary" href="${{escapeHtml(registro.url_gestionar)}}" target="_blank" rel="noopener noreferrer">Gestionar</a>`
            : '<span class="btn disabled">No aplica</span>';

          return `
            <tr>
              <td class="cell-truncate" title="${{doc}}">${{doc || "-"}}</td>
              <td class="cell-truncate" title="${{nombre}}">${{nombre || "-"}}</td>
              <td class="cell-truncate" title="${{programa}}">${{programa || "-"}}</td>
              <td class="cell-truncate" title="${{condicion}}">${{condicion || "-"}}</td>
              <td class="cell-truncate" title="${{estado}}"><span class="badge ${{badgeClass(registro.estado_visual)}}">${{estado}}</span></td>
              <td>${{consultaHtml}}</td>
              <td>${{gestionHtml}}</td>
            </tr>
          `;
        }}).join("");
      }}

      if (items.length === 0) {{
        tableSummary.textContent = "0 estudiantes visibles.";
      }} else {{
        const desde = inicio + 1;
        const hasta = Math.min(inicio + TAMANO_PAGINA, items.length);
        tableSummary.textContent = `Mostrando ${{desde}}-${{hasta}} de ${{items.length}} estudiante(s) (de ${{registros.length}} total).`;
      }}

      if (totalPaginas <= 1) {{
        paginationEl.innerHTML = "";
      }} else {{
        const botones = [];
        botones.push(`<button ${{paginaActual === 1 ? "disabled" : ""}} data-page="${{paginaActual - 1}}" aria-label="Página anterior">‹</button>`);
        for (let p = 1; p <= totalPaginas; p++) {{
          const esBorde = p === 1 || p === totalPaginas || Math.abs(p - paginaActual) <= 1;
          if (esBorde) {{
            botones.push(`<button class="${{p === paginaActual ? "active" : ""}}" data-page="${{p}}">${{p}}</button>`);
          }} else if (Math.abs(p - paginaActual) === 2) {{
            botones.push('<span class="muted">…</span>');
          }}
        }}
        botones.push(`<button ${{paginaActual === totalPaginas ? "disabled" : ""}} data-page="${{paginaActual + 1}}" aria-label="Página siguiente">›</button>`);
        paginationEl.innerHTML = botones.join("");
        paginationEl.querySelectorAll("button[data-page]").forEach((btn) => {{
          btn.addEventListener("click", () => cambiarPagina(Number(btn.dataset.page)));
        }});
      }}

      guardarEstadoUI();
    }}

    exportCsvBtn.addEventListener("click", () => {{
      const items = filtrarRegistros();
      const encabezados = ["Documento", "Estudiante", "Programa", "Condición", "Estado", "Origen", "URL consulta"];
      const filasCsv = [encabezados.map(escaparCeldaCsv).join(";")];
      items.forEach((r) => {{
        const origen = r.desde_cache ? "Caché" : "Consulta en línea";
        const url = esUrlSegura(r.url_consulta) ? r.url_consulta : "";
        filasCsv.push(
          [r.documento, r.nombre, r.programa, r.condicion, r.estado, origen, url]
            .map(escaparCeldaCsv)
            .join(";")
        );
      }});
      const blob = new Blob(["\\uFEFF" + filasCsv.join("\\r\\n")], {{ type: "text/csv;charset=utf-8;" }});
      const urlObj = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = urlObj;
      a.download = `matricula_${{PERIODO_ACTUAL}}_filtrado.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(urlObj);
    }});

    clearFiltersBtn.addEventListener("click", () => {{
      searchInput.value = "";
      programFilter.value = "todos";
      conditionFilter.value = "todos";
      activeProgram = "todos";
      activeCondition = "todos";
      setActiveFilter("todos");
    }});

    // ==========================================================================
    // GRAFICO DE TORTA (soporta 100% en un solo estado)
    // ==========================================================================
    function polarToCartesian(cx, cy, r, angle) {{
      return {{
        x: cx + r * Math.cos((angle - 90) * Math.PI / 180),
        y: cy + r * Math.sin((angle - 90) * Math.PI / 180)
      }};
    }}

    function piePath(cx, cy, r, startAngle, endAngle) {{
      const start = polarToCartesian(cx, cy, r, endAngle);
      const end = polarToCartesian(cx, cy, r, startAngle);
      const largeArcFlag = endAngle - startAngle <= 180 ? 0 : 1;
      return `M ${{cx}} ${{cy}} L ${{start.x}} ${{start.y}} A ${{r}} ${{r}} 0 ${{largeArcFlag}} 0 ${{end.x}} ${{end.y}} Z`;
    }}

    const pieChartEl = document.getElementById("pieChart");
    const pieDetailEl = document.getElementById("pieDetail");
    const totalGeneral = summary.pendientes + summary.pagados + summary.generados + summary.otros;

    function renderPieChart() {{
      const entries = [
        [ESTADO_PENDIENTE, summary.pendientes],
        [ESTADO_PAGADO, summary.pagados],
        [ESTADO_GENERADO, summary.generados]
      ];
      if (summary.otros > 0) entries.push([ESTADO_OTRO, summary.otros]);

      const noCero = entries.filter(([, val]) => val > 0);
      const total = totalGeneral || 1;
      let shapes = "";

      if (noCero.length === 1) {{
        const [label, value] = noCero[0];
        shapes = `<circle class="pie-slice" tabindex="0" role="button" data-label="${{escapeHtml(label)}}" data-value="${{value}}" data-porcentaje="100.0" aria-label="${{escapeHtml(label)}}: ${{value}} estudiantes (100%)" cx="145" cy="140" r="98" fill="${{colorMap[label]}}" stroke="var(--pie-slice-stroke)" stroke-width="3"></circle>`;
      }} else {{
        let current = 0;
        noCero.forEach(([label, value]) => {{
          const angle = (value / total) * 360;
          const path = piePath(145, 140, 98, current, current + angle);
          const porcentaje = ((value / total) * 100).toFixed(1);
          shapes += `<path class="pie-slice" tabindex="0" role="button" data-label="${{escapeHtml(label)}}" data-value="${{value}}" data-porcentaje="${{porcentaje}}" aria-label="${{escapeHtml(label)}}: ${{value}} estudiantes" d="${{path}}" fill="${{colorMap[label]}}" stroke="var(--pie-slice-stroke)" stroke-width="3"></path>`;
          current += angle;
        }});
      }}

      pieChartEl.innerHTML = `
        ${{shapes}}
        <circle id="pieCenterCircle" cx="145" cy="140" r="48" fill="var(--pie-center)" role="button" tabindex="0" aria-label="Restablecer selección"></circle>
        <text id="pieCenterValue" x="145" y="133" text-anchor="middle" font-size="32" font-weight="700" fill="var(--text)">${{totalGeneral}}</text>
        <text id="pieCenterLabel" x="145" y="156" text-anchor="middle" font-size="11.5" fill="var(--muted)">estudiantes</text>
      `;
    }}

    function mostrarDetallePie(slice) {{
      const label = slice.dataset.label;
      const value = Number(slice.dataset.value);
      const porcentaje = slice.dataset.porcentaje;
      const color = colorMap[label] || "var(--otro)";

      pieChartEl.querySelectorAll(".pie-slice").forEach((el) => el.classList.remove("is-active"));
      slice.classList.add("is-active");
      if (!pieDetailEl) return;

      const conteosCondicion = {{}};
      registros.forEach((registro) => {{
        if (estadoAgrupado(registro.estado) !== label) return;
        const clave = (registro.condicion || "").trim() || "Sin condición";
        conteosCondicion[clave] = (conteosCondicion[clave] || 0) + 1;
      }});
      const filasCondicion = Object.entries(conteosCondicion).sort((a, b) => b[1] - a[1]);
      const condicionHtml = filasCondicion.length
        ? `<div class="pie-detail-chips">${{filasCondicion.map(([cond, cant]) => `<span class="pie-detail-chip">${{escapeHtml(cond)}}: <strong>${{cant}}</strong></span>`).join("")}}</div>`
        : "";

      const conteosPrograma = calcularDesglosePorPrograma(label, "todos");
      const filasPrograma = Object.entries(conteosPrograma).sort((a, b) => b[1] - a[1]);
      const topProgramas = filasPrograma.slice(0, 8);
      const restoProgramas = filasPrograma.length - topProgramas.length;
      const filasProgramaHtml = topProgramas.length
        ? topProgramas.map(([programa, cantidad]) => {{
            const pctPrograma = value ? ((cantidad / value) * 100).toFixed(1) : "0.0";
            const etiquetaPrograma = escapeHtml(programa || "Sin escuela/programa");
            return `
              <div class="pie-detail-row">
                <div class="pie-detail-row-top">
                  <span class="pie-detail-row-label" title="${{etiquetaPrograma}}">${{etiquetaPrograma}}</span>
                  <span class="pie-detail-row-value">${{cantidad}}</span>
                </div>
                <div class="pie-detail-bar"><span style="width:${{pctPrograma}}%; background:${{color}}"></span></div>
              </div>
            `;
          }}).join("")
        : '<p class="pie-detail-empty">Sin registros para este estado.</p>';
      const masProgramasHtml = restoProgramas > 0
        ? `<p class="pie-detail-more">+ ${{restoProgramas}} escuela(s)/programa(s) más.</p>`
        : "";

      pieDetailEl.innerHTML = `
        <div class="pie-detail-header">
          <span class="pie-detail-label"><i class="swatch" style="background:${{color}}"></i>${{escapeHtml(label)}}</span>
          <span class="pie-detail-value">${{value}}</span>
          <span class="pie-detail-percent">${{escapeHtml(porcentaje)}}% del total evaluado</span>
        </div>
        ${{condicionHtml}}
        <div class="pie-detail-breakdown">
          <h3>Por escuela/programa</h3>
          ${{filasProgramaHtml}}
          ${{masProgramasHtml}}
        </div>
        <button type="button" class="pie-detail-btn" id="pieDetailVerTabla" data-estado="${{encodeURIComponent(label)}}">Ver estos estudiantes en la tabla</button>
      `;
      pieDetailEl.classList.add("has-selection");
    }}

    function restablecerPie() {{
      pieChartEl.querySelectorAll(".pie-slice").forEach((el) => el.classList.remove("is-active"));
      if (pieDetailEl) {{
        pieDetailEl.innerHTML = '<span class="pie-detail-placeholder">Toca una porción de la torta para ver el detalle de ese estado.</span>';
        pieDetailEl.classList.remove("has-selection");
      }}
    }}

    function manejarSeleccionPie(target) {{
      const slice = target.closest(".pie-slice");
      if (slice) {{
        if (slice.classList.contains("is-active")) restablecerPie();
        else mostrarDetallePie(slice);
        return true;
      }}
      if (target.closest("#pieCenterCircle")) {{
        restablecerPie();
        return true;
      }}
      return false;
    }}

    pieChartEl.addEventListener("click", (event) => manejarSeleccionPie(event.target));
    pieChartEl.addEventListener("keydown", (event) => {{
      if (event.key !== "Enter" && event.key !== " ") return;
      if (manejarSeleccionPie(event.target)) event.preventDefault();
    }});

    pieDetailEl.addEventListener("click", (event) => {{
      const boton = event.target.closest("#pieDetailVerTabla");
      if (!boton) return;
      const estado = decodeURIComponent(boton.dataset.estado || "todos");
      setActiveFilter(estado);
      mostrarTablaInteractiva();
      tableSection.scrollIntoView({{ behavior: "smooth", block: "start" }});
    }});

    // ==========================================================================
    // MODAL DE DESGLOSE (con gestion de foco)
    // ==========================================================================
    const modalOverlay = document.getElementById("statModal");
    const modalTitle = document.getElementById("modalTitle");
    const modalSubtitle = document.getElementById("modalSubtitle");
    const modalConditionFilter = document.getElementById("modalConditionFilter");
    const modalGrid = document.getElementById("modalGrid");
    const modalTotal = document.getElementById("modalTotal");
    const modalClose = document.getElementById("modalClose");

    const condicionesUnicas = Array.from(
      new Set(registros.map((registro) => (registro.condicion || "").trim()).filter(Boolean))
    ).sort();

    let modalFiltroActivo = "todos";
    let modalCondicionActiva = "todos";
    let ultimoElementoEnfocado = null;

    const etiquetasMetrica = {{
      [ESTADO_PENDIENTE]: "Pendientes",
      [ESTADO_PAGADO]: "Pagados",
      [ESTADO_GENERADO]: "Generaron recibo",
      [ESTADO_OTRO]: "Error / Revisión",
      "todos": "Total evaluado"
    }};

    function calcularDesglosePorPrograma(filtro, condicion) {{
      const conteos = {{}};
      registros.forEach((registro) => {{
        if (filtro !== "todos" && estadoAgrupado(registro.estado) !== filtro) return;
        if (condicion !== "todos" && (registro.condicion || "").trim() !== condicion) return;
        const clave = (registro.programa || "").trim();
        conteos[clave] = (conteos[clave] || 0) + 1;
      }});
      return conteos;
    }}

    function renderModalCondicionChips() {{
      const opciones = ["todos", ...condicionesUnicas];
      modalConditionFilter.innerHTML = opciones.map((valor) => `
        <button type="button" class="modal-chip${{valor === modalCondicionActiva ? " active" : ""}}" data-condicion="${{escapeHtml(valor)}}">
          ${{valor === "todos" ? "Todas las condiciones" : escapeHtml(valor)}}
        </button>
      `).join("");
    }}

    function renderModalContenido() {{
      const etiqueta = etiquetasMetrica[modalFiltroActivo] || modalFiltroActivo;
      const conteos = calcularDesglosePorPrograma(modalFiltroActivo, modalCondicionActiva);
      const filas = Object.entries(conteos).sort((a, b) => b[1] - a[1]);
      const total = filas.reduce((acc, [, valor]) => acc + valor, 0);
      const sufijoCondicion = modalCondicionActiva === "todos" ? "" : ` · Condición: ${{modalCondicionActiva}}`;

      modalTitle.textContent = `Desglose por escuela/programa — ${{etiqueta}}`;
      modalSubtitle.textContent = `Distribución de "${{etiqueta}}"${{sufijoCondicion}} agrupada por escuela/programa. Haz clic en una escuela/programa para filtrar la tabla.`;
      modalGrid.innerHTML = filas.length
        ? filas.map(([clave, valor]) => {{
            const etiquetaPrograma = escapeHtml(clave || "Sin escuela/programa");
            const esClicable = Boolean(clave);
            return `
              <div class="modal-item${{esClicable ? " modal-item-clickable" : ""}}" data-programa="${{encodeURIComponent(clave)}}"${{esClicable ? ' role="button" tabindex="0"' : ""}} title="${{esClicable ? "Filtrar la tabla por esta escuela/programa" : ""}}">
                <span class="modal-item-label">${{etiquetaPrograma}}</span>
                <span class="modal-item-value">${{valor}}</span>
              </div>
            `;
          }}).join("")
        : '<div class="modal-empty">Sin registros para esta categoría.</div>';
      modalTotal.textContent = total;
    }}

    function abrirModal(filtro) {{
      ultimoElementoEnfocado = document.activeElement;
      modalFiltroActivo = filtro;
      modalCondicionActiva = "todos";
      renderModalCondicionChips();
      renderModalContenido();

      modalOverlay.classList.remove("hidden");
      modalOverlay.setAttribute("aria-hidden", "false");
      requestAnimationFrame(() => {{
        modalOverlay.classList.add("is-open");
        modalClose.focus();
      }});
    }}

    function cerrarModal(restaurarFoco = true) {{
      modalOverlay.classList.remove("is-open");
      modalOverlay.setAttribute("aria-hidden", "true");
      setTimeout(() => {{
        if (!modalOverlay.classList.contains("is-open")) {{
          modalOverlay.classList.add("hidden");
        }}
      }}, 220);
      if (restaurarFoco && ultimoElementoEnfocado && typeof ultimoElementoEnfocado.focus === "function") {{
        ultimoElementoEnfocado.focus();
      }}
      ultimoElementoEnfocado = null;
    }}

    modalClose.addEventListener("click", () => cerrarModal(true));
    modalOverlay.addEventListener("click", (event) => {{
      if (event.target === modalOverlay) cerrarModal(true);
    }});
    document.addEventListener("keydown", (event) => {{
      if (event.key === "Escape" && modalOverlay.classList.contains("is-open")) cerrarModal(true);
    }});

    modalConditionFilter.addEventListener("click", (event) => {{
      const boton = event.target.closest(".modal-chip");
      if (!boton) return;
      modalCondicionActiva = boton.dataset.condicion;
      renderModalCondicionChips();
      renderModalContenido();
    }});

    function aplicarFiltroDesdeModal(programaCodificado) {{
      const programa = decodeURIComponent(programaCodificado || "");
      if (!programa) return;
      programFilter.value = programa;
      activeProgram = programFilter.value === programa ? programa : "todos";
      if (modalCondicionActiva !== "todos") {{
        conditionFilter.value = modalCondicionActiva;
        activeCondition = conditionFilter.value === modalCondicionActiva ? modalCondicionActiva : "todos";
      }}
      cerrarModal(false);
      setActiveFilter(modalFiltroActivo);
      mostrarTablaInteractiva();
      tableSection.scrollIntoView({{ behavior: "smooth", block: "start" }});
    }}

    modalGrid.addEventListener("click", (event) => {{
      const item = event.target.closest(".modal-item-clickable");
      if (item) aplicarFiltroDesdeModal(item.dataset.programa);
    }});
    modalGrid.addEventListener("keydown", (event) => {{
      if (event.key !== "Enter" && event.key !== " ") return;
      const item = event.target.closest(".modal-item-clickable");
      if (!item) return;
      event.preventDefault();
      aplicarFiltroDesdeModal(item.dataset.programa);
    }});

    // ==========================================================================
    // SINCRONIZACION DE FILTROS Y EVENTOS
    // ==========================================================================
    function setActiveFilter(filter, reiniciarPagina = true) {{
      activeFilter = filter;
      filterButtons.forEach((item) => item.classList.toggle("active", item.dataset.filter === filter));
      statCards.forEach((item) => item.classList.toggle("active", item.dataset.statFilter === filter));
      renderTable(reiniciarPagina);
    }}

    filterButtons.forEach((button) => {{
      button.addEventListener("click", () => setActiveFilter(button.dataset.filter));
    }});

    statCards.forEach((card) => {{
      card.addEventListener("click", () => {{
        setActiveFilter(card.dataset.statFilter);
        abrirModal(card.dataset.statFilter);
      }});
      card.addEventListener("keydown", (event) => {{
        if (event.key === "Enter" || event.key === " ") {{
          event.preventDefault();
          setActiveFilter(card.dataset.statFilter);
          abrirModal(card.dataset.statFilter);
        }}
      }});
    }});

    let debounceTimer = null;
    searchInput.addEventListener("input", () => {{
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => renderTable(true), 180);
    }});
    programFilter.addEventListener("change", () => {{
      activeProgram = programFilter.value;
      renderTable(true);
    }});
    conditionFilter.addEventListener("change", () => {{
      activeCondition = conditionFilter.value;
      renderTable(true);
    }});

    // ==========================================================================
    // INICIALIZACION (restaura estado previo tras recarga automatica)
    // ==========================================================================
    renderPieChart();

    const estadoPrevio = cargarEstadoUI();
    if (estadoPrevio) {{
      if (typeof estadoPrevio.refreshPaused === "boolean") refreshPaused = estadoPrevio.refreshPaused;
      if (typeof estadoPrevio.searchTerm === "string") searchInput.value = estadoPrevio.searchTerm;
      if (typeof estadoPrevio.activeProgram === "string") {{
        programFilter.value = estadoPrevio.activeProgram;
        activeProgram = programFilter.value === estadoPrevio.activeProgram ? estadoPrevio.activeProgram : "todos";
      }}
      if (typeof estadoPrevio.activeCondition === "string") {{
        conditionFilter.value = estadoPrevio.activeCondition;
        activeCondition = conditionFilter.value === estadoPrevio.activeCondition ? estadoPrevio.activeCondition : "todos";
      }}
      if (estadoPrevio.sortCol) {{
        sortCol = estadoPrevio.sortCol;
        sortDir = estadoPrevio.sortDir === "desc" ? "desc" : "asc";
        actualizarCabecerasOrden();
      }}
      if (Number.isInteger(estadoPrevio.paginaActual) && estadoPrevio.paginaActual > 0) {{
        paginaActual = estadoPrevio.paginaActual;
      }}
      if (estadoPrevio.tableExpanded) mostrarTablaInteractiva();
      const filtroValido = filterButtons.some((b) => b.dataset.filter === estadoPrevio.activeFilter)
        ? estadoPrevio.activeFilter
        : "todos";
      setActiveFilter(filtroValido, false);
    }} else {{
      setActiveFilter("todos", true);
    }}

    renderizarCuentaRegresiva();
  </script>
</body>
</html>
"""

    if progreso:
        progreso.actualizar(len(registros), "Generando HTML para dashboard", f"Actualizando {Path(ruta_html).name}...")
    Path(ruta_html).write_text(html, encoding="utf-8")
    print(f"Dashboard HTML actualizado en: {ruta_html}")
