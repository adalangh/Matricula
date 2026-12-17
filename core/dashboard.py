"""
Generacion del dashboard HTML autonomo (HTML + CSS + JS embebidos, sin
depender de un servidor). El diseño visual y la logica de filtros/modal se
mantienen igual que en el script original; lo nuevo es la seccion de
"Tendencia historica" (construir_seccion_tendencia), alimentada por el
historial que ahora se guarda en SQLite (ver almacenamiento.py) en vez de
perderse entre una corrida y la siguiente.
"""

import json
from datetime import timedelta
from html import escape
from pathlib import Path


def construir_resumen(registros):
    resumen = {
        "Ya pagó": 0,
        "Ya generó recibo": 0,
        "No ha generado datos": 0,
    }
    for registro in registros:
        estado = registro["estado"]
        if estado in resumen:
            resumen[estado] += 1
        else:
            resumen["Ya pagó"] += 1
    return resumen


def _sparkline_svg(historial, clave, color):
    """Mini grafico de linea (sin ejes) para el fondo de una tarjeta de
    indicador, mostrando la tendencia reciente de esa metrica. Devuelve ""
    si no hay al menos 2 puntos de historial."""
    if not historial or len(historial) < 2:
        return ""

    puntos_valores = [h[clave] for h in historial[-12:]]  # ultimas 12 corridas
    ancho, alto = 120, 34
    maximo = max(puntos_valores) or 1
    minimo = min(puntos_valores)
    rango = (maximo - minimo) or 1
    n = len(puntos_valores)
    paso_x = ancho / max(1, n - 1)

    puntos = []
    for i, valor in enumerate(puntos_valores):
        x = i * paso_x
        y = alto - ((valor - minimo) / rango) * (alto - 4) - 2
        puntos.append(f"{x:.1f},{y:.1f}")

    return (
        f'<svg class="stat-sparkline" viewBox="0 0 {ancho} {alto}" preserveAspectRatio="none" aria-hidden="true">'
        f'<polyline points="{" ".join(puntos)}" fill="none" stroke="{color}" '
        f'stroke-width="2" stroke-linejoin="round" stroke-linecap="round" opacity="0.55" /></svg>'
    )


def _construir_seccion_tendencia(historial):
    """Grafico de lineas (SVG, sin JS) con la evolucion de pagados/generados/
    pendientes a lo largo de las ultimas corridas. Se omite si aun no hay
    suficiente historial (menos de 2 puntos)."""
    if not historial or len(historial) < 2:
        return ""

    ancho, alto = 700, 220
    margen_izq, margen_der, margen_top, margen_bot = 46, 16, 16, 28
    plot_ancho = ancho - margen_izq - margen_der
    plot_alto = alto - margen_top - margen_bot

    max_valor = max((h["total"] for h in historial), default=1) or 1
    n = len(historial)
    paso_x = plot_ancho / max(1, n - 1)

    def puntos(clave):
        pts = []
        for i, h in enumerate(historial):
            x = margen_izq + i * paso_x
            y = margen_top + plot_alto - (h[clave] / max_valor) * plot_alto
            pts.append(f"{x:.1f},{y:.1f}")
        return " ".join(pts)

    series = (
        ("pagados", "var(--pagado)", "Ya pagó"),
        ("generados", "var(--generado)", "Ya generó recibo"),
        ("pendientes", "var(--pendiente)", "No ha generado datos"),
    )

    lineas_svg = "".join(
        f'<polyline points="{puntos(clave)}" fill="none" stroke="{color}" '
        f'stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" />'
        for clave, color, _ in series
    )

    # Lineas guia horizontales (0%, 50%, 100% del maximo) para dar referencia.
    guias_svg = "".join(
        f'<line x1="{margen_izq}" y1="{margen_top + plot_alto * frac:.1f}" '
        f'x2="{ancho - margen_der}" y2="{margen_top + plot_alto * frac:.1f}" '
        f'stroke="var(--border)" stroke-width="1" />'
        for frac in (0, 0.5, 1)
    )

    etiqueta_inicio = escape(str(historial[0].get("fecha", ""))[:16])
    etiqueta_fin = escape(str(historial[-1].get("fecha", ""))[:16])

    leyenda_html = "".join(
        f'<span><i class="tendencia-swatch" style="background:{color}"></i>{escape(etiqueta)}</span>'
        for _, color, etiqueta in series
    )

    return f"""
    <section class="tendencia-panel">
      <style>
        .tendencia-panel {{
          background: var(--panel);
          border: 1px solid var(--border);
          border-radius: 16px;
          box-shadow: var(--shadow);
          padding: 18px 20px;
          margin: 18px 0;
        }}
        .tendencia-panel h2 {{
          margin: 0 0 4px;
          font-size: 15px;
          color: var(--heading);
        }}
        .tendencia-panel p {{
          margin: 0 0 10px;
          font-size: 12px;
          color: var(--muted);
        }}
        .tendencia-legend {{
          display: flex;
          gap: 14px;
          font-size: 12px;
          color: var(--muted);
          margin-top: 6px;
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
        .tendencia-ejes {{
          display: flex;
          justify-content: space-between;
          font-size: 11px;
          color: var(--muted);
          margin-top: 2px;
        }}
      </style>
      <h2>Tendencia histórica</h2>
      <p>Evolución de las últimas {n} actualizaciones guardadas para este período.</p>
      <svg viewBox="0 0 {ancho} {alto}" width="100%" height="220" role="img" aria-label="Tendencia histórica de estados">
        {guias_svg}
        {lineas_svg}
      </svg>
      <div class="tendencia-ejes"><span>{etiqueta_inicio}</span><span>{etiqueta_fin}</span></div>
      <div class="tendencia-legend">{leyenda_html}</div>
    </section>
    """


def generar_dashboard_html(registros, ruta_html, intervalo_minutos, fecha_actualizacion, periodo, numero_actualizacion,
                            progreso=None, historial=None):
    # --- Datos que se inyectan en el HTML/JS ---
    resumen = construir_resumen(registros)  # conteos por estado
    total = len(registros)
    pendientes = resumen["No ha generado datos"]
    pagados = resumen["Ya pagó"]
    generados = resumen["Ya generó recibo"]
    porcentaje_pagado = round((pagados / total) * 100) if total else 0
    siguiente_ejecucion = fecha_actualizacion + timedelta(minutes=intervalo_minutos)
    datos_json = json.dumps(registros, ensure_ascii=False)  # registros -> JSON para el JS del dashboard

    # Lista de programas/escuelas distintos, para el <select> de filtro y para el desglose del modal.
    programas = sorted({registro["programa"] for registro in registros if registro["programa"]})
    options_programa = "".join(
        f'<option value="{escape(programa)}">{escape(programa)}</option>'
        for programa in programas
    )
    # Lista de condiciones distintas (Nuevo/Antiguo, etc.), para el <select>
    # de filtro y para los chips de condicion dentro del modal.
    condiciones_disponibles = sorted({registro["condicion"] for registro in registros if registro["condicion"]})
    options_condicion = "".join(
        f'<option value="{escape(condicion)}">{escape(condicion)}</option>'
        for condicion in condiciones_disponibles
    )


    # NUEVO: seccion de tendencia historica (grafico de lineas armado del
    # lado del servidor con SVG puro, a partir del historial guardado en
    # SQLite). Si aun no hay al menos 2 corridas registradas, se omite.
    tendencia_html = _construir_seccion_tendencia(historial)

    # NUEVO: mini-sparklines por tarjeta de indicador (misma fuente de datos
    # que la tendencia historica), para que cada numero muestre tambien su
    # direccion reciente sin tener que abrir el grafico completo.
    spark_pendientes = _sparkline_svg(historial, "pendientes", "var(--pendiente)")
    spark_pagados = _sparkline_svg(historial, "pagados", "var(--pagado)")
    spark_generados = _sparkline_svg(historial, "generados", "var(--generado)")
    spark_total = _sparkline_svg(historial, "total", "var(--otro)")

    # A partir de aqui, "html" es un solo string gigante con la pagina completa (HTML + CSS + JavaScript) que se guarda tal cual en disco.
    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="refresh" content="{intervalo_minutos * 60}">
  <title>Dashboard de matricula periodo {escape(periodo)}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;600;700&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">

  <style>
    /* ==========================================================================
       PALETA DE COLORES (variables CSS) - colores institucionales UNAD y colores de estado (pendiente/pagado/generado) reutilizados en todo el dashboard.
       Incluye variante de tema oscuro (data-theme="dark" en <html>), activable
       con el boton de la topbar; la preferencia se recuerda en localStorage.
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
      --text: #172233;
      --muted: #5b6b80;
      --border: #c7d5e6;
      --shadow: 0 18px 40px rgba(0, 31, 63, 0.10);
      --pendiente: #F7941D;
      --pagado: #1E8449;
      --generado: #003366;
      --otro: #6b7a90;
      --accent: #003366;
      --accent-2: #F7941D;
      /* Color de titulos/textos destacados: navy institucional en claro,
         claro y legible en oscuro. Todo lo que antes usaba directamente
         --azul-unad-oscuro para TEXTO ahora usa esta variable; los usos de
         --azul-unad-oscuro como FONDO (topbar, hero-metric, etc.) no cambian. */
      --heading: var(--azul-unad-oscuro);
    }}

    html[data-theme="dark"] {{
      --heading: #cfe0f5;
      --bg: #0d1420;
      --bg-soft: #131c2b;
      --panel: #161f2e;
      --text: #e7edf5;
      --muted: #93a2b8;
      --border: #263349;
      --shadow: 0 18px 40px rgba(0, 0, 0, 0.45);
      --pendiente: #ffab4d;
      --pagado: #3ec77a;
      --generado: #5b9fe0;
      --otro: #8a99b0;
    }}

    /* Reset basico: todo usa box-sizing: border-box para que padding y border no aumenten el tamano declarado de los elementos. */
    * {{ box-sizing: border-box; }}
    /* Fondo general de la pagina, tipografia y el padding-top que deja espacio libre para el topbar fijo que va encima de todo. */
    body {{
      margin: 0;
      padding-top: 80px;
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
    h1, h2, h3, .hero h1, .stat strong, .percent_var, .topbar-titles strong {{
      font-family: var(--font-display);
    }}
    /* Numeros de indicadores: fuente display + tabular-nums para que los digitos
       no "bailen" de ancho al actualizarse, y con mas peso para que dominen
       la jerarquia visual de cada tarjeta. */
    .stat strong {{
      font-variant-numeric: tabular-nums;
      font-weight: 700;
    }}
    /* ==========================================================================
       TOPBAR (banner superior fijo)
       Barra fija en la parte superior con el logo UNAD, el titulo del sistema, el periodo actual y el contador de actualizacion. Se queda
       visible aunque el usuario haga scroll (position: fixed).
       ========================================================================== */
    .topbar {{
      position: fixed;
      top: 0;
      left: 0;
      width: 100%;
      z-index: 100;
      background: linear-gradient(90deg, var(--azul-unad-oscuro), var(--azul-unad));
      border-bottom: 4px solid var(--naranja-unad);
      color: #ffffff;
      padding: 14px 0;
    }}
    .topbar-inner {{
      width: min(1180px, calc(100% - 96px));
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
      padding-left: 6px;
    }}
    .topbar-logo {{
      height: 42px;
      width: auto;
      display: block;
      border-radius: 8px;
      background: #ffffff;
      padding: 8px 16px;
      object-fit: contain;
    }}
    .topbar-titles {{
      line-height: 1.25;
    }}
    .topbar-titles strong {{
      display: block;
      font-size: 15px;
      letter-spacing: 0.02em;
    }}
    .topbar-titles span {{
      display: block;
      font-size: 12px;
      color: rgba(255,255,255,0.75);
    }}
    .topbar-meta {{
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 10px;
      flex-wrap: wrap;
      margin-left: auto;
    }}
    .topbar-tag {{
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      background: rgba(255,255,255,0.12);
      border: 1px solid rgba(255,255,255,0.25);
      border-radius: 999px;
      padding: 8px 14px;
    }}
    .topbar-update {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      font-size: 12px;
      font-weight: 600;
      color: rgba(255,255,255,0.92);
      background: rgba(255,255,255,0.08);
      border: 1px solid rgba(255,255,255,0.2);
      border-radius: 999px;
      padding: 8px 14px;
      white-space: nowrap;
    }}
    .update-dot {{
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: var(--naranja-unad);
      flex-shrink: 0;
    }}
    /* Botones de icono en la topbar: tema oscuro/claro e imprimir. */
    .topbar-actions {{
      display: flex;
      gap: 6px;
    }}
    .icon-btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 34px;
      height: 34px;
      border-radius: 999px;
      border: 1px solid rgba(255,255,255,0.25);
      background: rgba(255,255,255,0.08);
      color: #ffffff;
      cursor: pointer;
      transition: background 0.15s ease, transform 0.15s ease;
    }}
    .icon-btn:hover {{ background: rgba(255,255,255,0.18); }}
    .icon-btn:active {{ transform: scale(0.94); }}
    /* Contenedor centrado que limita el ancho maximo de todo el dashboard. */
    .shell {{
      width: min(1400px, calc(100% - 64px));
      margin: 24px auto 40px;
    }}
    /* Tarjeta blanca principal (con sombra y borde superior de color) que envuelve TODO el contenido: resumen-view, boton de tabla y la tabla. */
    .dashboard-card {{
      background: var(--panel);
      border: 1.5px solid var(--border);
      border-top: 4px solid var(--azul-unad);
      border-radius: 24px;
      box-shadow: var(--shadow);
      padding: 32px;
      display: flex;
      flex-direction: column;
      gap: 28px;
    }}
    /* ==========================================================================
       RESUMEN-VIEW: contenedor unico que agrupa el hero (titulo) y la cuadricula "overview" (tarjetas + graficos). Se dimensiona para
       ocupar casi toda la altura visible de la pantalla y centra su contenido verticalmente.
       ========================================================================== */
    .resumen-view {{
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 20px;
      min-height: calc(100vh - 280px);
    }}
    /* HERO: titulo, texto introductorio y periodo actual, centrados. */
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
      margin-bottom: 12px;
    }}
    h1 {{
      margin: 0;
      font-size: clamp(22px, 2.6vw, 34px);
      line-height: 1.15;
      color: var(--heading);
    }}
    .sub {{
      color: var(--muted);
      font-size: 15px;
      margin-top: 12px;
      max-width: 100%;
    }}
    .grid {{
      display: grid;
      gap: 20px;
    }}

    /* Metrica hero: el numero grande y solitario que ancla la jerarquia
       visual de toda la vista (el resto de tarjetas quedan como soporte). */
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
      min-width: 168px;
      box-shadow: var(--shadow);
      border-bottom: 4px solid var(--naranja-unad);
    }}
    .hero-metric-value {{
      font-family: var(--font-display);
      font-size: 44px;
      font-weight: 700;
      line-height: 1;
      font-variant-numeric: tabular-nums;
    }}
    .hero-metric-label {{
      margin-top: 8px;
      font-size: 11.5px;
      line-height: 1.35;
      color: rgba(255,255,255,0.85);
    }}
    
    /* OVERVIEW: fila de 3 columnas -> tarjetas de indicadores | grafico de pastel | detalle de la seleccion. */
    .overview {{
      grid-template-columns: 1.05fr 0.85fr 1fr;
      align-items: start;
    }}
    
    /* Las 4 tarjetas (Pendientes/Pagados/Generaron recibo/Total) en una cuadricula compacta de 2x2, reducidas para que quepan bien en su columna. */
    .stats-column {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      grid-template-rows: auto auto;
      gap: 8px;
      align-self: start;
    }}
    
    /* Tarjeta individual de indicador (Pendientes/Pagados/etc), version compacta. El color (currentColor) lo define la clase de estado (.pendiente/.pagado/...). */
    .stat {{
      background: var(--bg-soft);
      border: 1px solid var(--border);
      border-top: 3px solid currentColor;
      border-radius: 10px;
      padding: 9px 11px;
      position: relative;
      overflow: hidden;
      display: flex;
      flex-direction: column;
      justify-content: center;
      min-height: 0;
    }}
    .stat::after {{
      content: "";
      position: absolute;
      inset: auto -20px -20px auto;
      width: 80px;
      height: 80px;
      border-radius: 50%;
      opacity: 0.10;
      background: currentColor;
    }}
    /* Mini grafico de tendencia de fondo dentro de cada tarjeta de indicador
       (ver _sparkline_svg en Python); se omite solo el <svg> si aun no hay
       historial, sin dejar hueco vacio. */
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
    }}
    .stat strong {{
      font-size: 30px;
      line-height: 1;
      display: block;
      margin-bottom: 2px;
      color: var(--text);
      letter-spacing: -0.01em;
    }}
    .stat span {{
      color: var(--muted);
      font-size: 10.5px;
      line-height: 1.25;
    }}
    
    /* Colores por estado, reutilizados en tarjetas, badges y graficos. */
    .pendiente {{ color: var(--pendiente); }}
    .pagado {{ color: var(--pagado); }}
    .generado {{ color: var(--generado); }}
    .otro {{ color: var(--otro); }}
    
    /* Panel que contiene el grafico de pastel (columna 2 del overview). */
    .chart-panel {{
      display: flex;
      flex-direction: column;
      padding-left: 18px;
      border-left: 1px solid var(--border);
    }}
    .chart-panel h2, .detail-panel h2, .overview-left h2 {{
      margin: 0 0 4px;
      font-size: 15px;
      color: var(--heading);
    }}
    .chart-panel p, .detail-panel > p, .overview-left > p {{
      margin: 0 0 12px;
      font-size: 12px;
      color: var(--muted);
    }}
    .chart-box {{
      min-height: 160px;
      max-height: 200px;
      flex: 1 1 auto;
      min-width: 0;
      display: grid;
      place-items: center;
    }}
    .legend {{
      display: flex;
      gap: 12px;
      flex-wrap: wrap;
      margin-top: 2px;
    }}
    .legend span {{
      display: inline-flex;
      gap: 8px;
      align-items: center;
      color: var(--muted);
      font-size: 12.5px;
    }}
    .swatch {{
      width: 12px;
      height: 12px;
      border-radius: 999px;
      display: inline-block;
    }}
    /* Porciones de la torta: cursor de mano, resaltado al pasar el mouse y
       al estar seleccionadas (logica de clic en <script>). */
    .pie-slice {{
      cursor: pointer;
      transition: opacity 0.15s ease, transform 0.15s ease, filter 0.15s ease;
      transform-origin: 145px 140px;
    }}
    .pie-slice:hover {{
      opacity: 0.88;
    }}
    .pie-slice.is-active {{
      transform: scale(1.035);
      filter: drop-shadow(0 6px 10px rgba(0, 31, 63, 0.28));
    }}
    #pieCenterCircle {{
      cursor: pointer;
    }}
    /* Panel de detalle: columna 3 del overview. Muestra, bien detallada, la
       informacion de la porcion seleccionada en la torta (cantidad, porcentaje,
       desglose por condicion y por escuela/programa). El centro de la torta
       siempre muestra el total general, no cambia con la seleccion. */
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
      min-height: 200px;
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
    .pie-detail-percent {{
      font-size: 13px;
      color: var(--muted);
    }}
    /* Chips con el desglose por condicion (Nuevo/Antiguo) del estado seleccionado. */
    .pie-detail-chips {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .pie-detail-chip {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 4px 10px;
      font-size: 11px;
      color: var(--muted);
    }}
    .pie-detail-chip strong {{
      color: var(--text);
    }}
    /* Desglose por escuela/programa del estado seleccionado, con mini barras de proporcion. */
    .pie-detail-breakdown h3 {{
      margin: 0 0 8px;
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
    }}
    .pie-detail-row {{
      margin-bottom: 8px;
    }}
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
    .pie-detail-row-value {{
      font-weight: 700;
      flex-shrink: 0;
    }}
    .pie-detail-bar {{
      width: 100%;
      height: 5px;
      border-radius: 999px;
      background: var(--border);
      overflow: hidden;
    }}
    .pie-detail-bar span {{
      display: block;
      height: 100%;
      border-radius: 999px;
    }}
    .pie-detail-more {{
      margin: 4px 0 0;
      font-size: 11px;
      color: var(--muted);
      font-style: italic;
    }}
    .pie-detail-empty {{
      margin: 0;
      font-size: 12px;
      color: var(--muted);
    }}
    /* Boton para saltar directo a la tabla filtrada por el estado seleccionado. */
    .pie-detail-btn {{
      margin-top: auto;
      align-self: stretch;
      border: 1px solid var(--azul-unad);
      background: transparent;
      color: var(--azul-unad);
      font-weight: 700;
      font-size: 12px;
      border-radius: 10px;
      padding: 9px 12px;
      cursor: pointer;
      transition: background 0.15s ease, color 0.15s ease;
    }}
    .pie-detail-btn:hover {{
      background: var(--azul-unad);
      color: #fff;
    }}
    /* ==========================================================================
       TABLA INTERACTIVA: barra de herramientas (buscador + selects de programa/condicion), fila de filtros por estado, y la tabla en si.
       ========================================================================== */
    .toolbar {{
      display: flex;
      gap: 12px;
      flex-wrap: wrap;
      align-items: center;
      margin-bottom: 18px;
    }}
    .menu {{
      display: inline-flex;
      background: var(--bg-soft);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 4px;
    }}
    .menu button, .filter-chip, .stat-filter {{
      border: 0;
      background: transparent;
      color: var(--muted);
      padding: 10px 16px;
      border-radius: 999px;
      cursor: pointer;
      font-weight: 600;
    }}
    .menu button.active, .filter-chip.active, .stat.active {{
      background: var(--panel);
      color: var(--heading);
      box-shadow: 0 8px 20px rgba(0, 31, 63, 0.12);
    }}
    .stat {{
      cursor: pointer;
      transition: transform 0.18s ease, box-shadow 0.18s ease, outline-color 0.18s ease;
    }}
    .stat:hover {{
      transform: translateY(-3px);
      box-shadow: 0 12px 24px rgba(0, 31, 63, 0.14);
    }}
    .stat:focus-visible {{
      outline: 2px solid rgba(0, 51, 102, 0.45);
      outline-offset: 2px;
    }}
    .stat.active {{
      outline: 2px solid rgba(0, 51, 102, 0.25);
      transform: translateY(-2px);
    }}
    .search {{
      flex: 1;
      min-width: 220px;
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px 14px;
      background: #fdfefe;
      color: var(--text);
      font-size: 14px;
    }}
    .select {{
      min-width: 220px;
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px 14px;
      background: #fdfefe;
      color: var(--text);
      font-size: 14px;
    }}
    /* Chips de filtro por estado (Todos/Pendientes/Pagados/Generaron recibo)
       en la misma fila que el resumen "X visibles de Y total". */
    .filters {{
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .filters-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 18px;
    }}
    .table-summary {{
      color: var(--muted);
      font-size: 13px;
      white-space: nowrap;
    }}
    /* Controles de paginacion, debajo de la tabla. */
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
    .pagination button:disabled {{
      opacity: 0.4;
      cursor: not-allowed;
    }}
    /* Contenedor con scroll horizontal para la tabla en pantallas angostas. */
    .table-wrap {{
      overflow: auto;
      border: 1px solid var(--border);
      border-radius: 16px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      min-width: 1080px;
      table-layout: fixed;
      background: white;
    }}
    th, td {{
      padding: 14px 16px;
      text-align: left;
      border-bottom: 1px solid #e7edf4;
      vertical-align: middle;
    }}
    /* Cada celda de texto se queda en una sola linea (sin desbordar ni empujar
       las demas columnas); si el contenido no cabe se recorta con "..." y el
       texto completo queda disponible en el atributo title (tooltip al pasar el mouse). */
    td.cell-truncate {{
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    th {{
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--heading);
      background: var(--bg-soft);
      position: sticky;
      top: 0;
    }}
    tr:hover td {{
      background: #f7fafd;
    }}
    
    /* Etiqueta de color que muestra el estado de cada estudiante en la tabla. */
    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      border-radius: 6px;
      padding: 8px 12px;
      font-weight: 700;
      font-size: 13px;
      color: white;
    }}
    .badge.pendiente {{ background: var(--pendiente); color: var(--azul-unad-oscuro); }}
    .badge.pagado {{ background: var(--pagado); }}
    .badge.generado {{ background: var(--generado); }}
    .badge.otro {{ background: var(--otro); }}
    .btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 10px 14px;
      border-radius: 6px;
      text-decoration: none;
      font-weight: 700;
      border: 1px solid transparent;
      transition: transform 0.18s ease, opacity 0.18s ease;
    }}
    .btn:hover {{ transform: translateY(-1px); }}
    .btn.primary {{
      background: linear-gradient(135deg, var(--naranja-unad), var(--naranja-unad-oscuro));
      color: white;
    }}
    .btn.disabled {{
      background: #e7edf4;
      color: #9aabbf;
      cursor: not-allowed;
      pointer-events: none;
    }}
    .hidden {{ display: none; }}
    .muted {{ color: var(--muted); }}
    /* Pie de pagina institucional, centrado debajo de la tarjeta principal. */
    .site-footer {{
      width: min(1400px, calc(100% - 64px));
      margin: 0 auto 32px;
      text-align: center;
      color: var(--muted);
      font-size: 13px;
      padding-top: 18px;
      border-top: 1px solid var(--border);
    }}
    .site-footer p {{
      margin: 0;
    }}
    /* ==========================================================================
       BOTON "Ver/Ocultar lista interactiva de estudiantes"
       La tabla empieza colapsada (ver .table-section.is-collapsed mas abajo); este boton la despliega/oculta al hacer clic (logica en el <script>).
       ========================================================================== */
    .table-toggle {{
      display: flex;
      justify-content: center;
      margin-top: 18px;
    }}
    .table-toggle-btn {{
      display: inline-flex;
      align-items: center;
      gap: 10px;
      background: var(--panel);
      border: 1.5px solid var(--border);
      color: var(--heading);
      font-weight: 700;
      font-size: 14px;
      padding: 12px 22px;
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
    .table-toggle-btn[aria-expanded="true"] .chevron {{
      transform: rotate(180deg);
    }}
    /* Seccion de la tabla: visible normalmente, pero con is-collapsed se oculta por completo (display:none) hasta que el usuario la despliega. */
    .table-section {{
      grid-column: 1 / -1;
      padding-top: 28px;
      border-top: 1px solid var(--border);
      animation: desplegarTabla 0.28s ease;
    }}
    .table-section.is-collapsed {{
      display: none;
    }}
    @keyframes desplegarTabla {{
      from {{ opacity: 0; transform: translateY(-6px); }}
      to {{ opacity: 1; transform: translateY(0); }}
    }}
    /* ==========================================================================
       MODAL "Desglose por escuela/programa"
       Ventana flotante que aparece al hacer clic en una tarjeta de indicador. Overlay semitransparente + caja centrada con animacion de entrada/salida.
       ========================================================================== */
    .modal-overlay {{
      position: fixed;
      inset: 0;
      z-index: 1000;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 20px;
      background: rgba(0, 31, 63, 0.55);
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.22s ease;
    }}
    .modal-overlay.hidden {{
      display: none;
    }}
    .modal-overlay.is-open {{
      opacity: 1;
      pointer-events: auto;
    }}
    .modal-box {{
      width: min(760px, 94vw);
      max-height: 88vh;
      display: flex;
      flex-direction: column;
      background: var(--panel);
      border-radius: 20px;
      box-shadow: var(--shadow);
      overflow: hidden;
      transform: translateY(18px) scale(0.96);
      opacity: 0;
      transition: transform 0.24s ease, opacity 0.24s ease;
    }}
    .modal-overlay.is-open .modal-box {{
      transform: translateY(0) scale(1);
      opacity: 1;
    }}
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
    .modal-header h3 {{
      margin: 0;
      font-size: 16px;
      line-height: 1.3;
    }}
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
    .modal-close:hover {{
      background: rgba(255, 255, 255, 0.26);
      transform: scale(1.05);
    }}
    .modal-body {{
      padding: 16px 22px;
      overflow-y: auto;
      flex: 1 1 auto;
      min-height: 0;
      scrollbar-width: thin;
      scrollbar-color: var(--border) transparent;
    }}
    .modal-body p {{
      margin: 0 0 12px;
      color: var(--muted);
      font-size: 13px;
    }}
    
    /* Chips "Todas las condiciones / Nuevo / Antiguo" dentro del modal, para cruzar el desglose por escuela con la condicion del estudiante. */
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
      transition: background 0.15s ease, color 0.15s ease, box-shadow 0.15s ease;
    }}
    .modal-chip:hover {{
      color: var(--heading);
    }}
    .modal-chip.active {{
      background: var(--azul-unad);
      border-color: var(--azul-unad);
      color: #ffffff;
      box-shadow: 0 6px 14px rgba(0, 51, 102, 0.22);
    }}
    
    /* Cuadricula responsiva con una tarjeta por escuela/programa; se adapta sola al ancho disponible (mas columnas en pantallas anchas). */
    .modal-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
      gap: 10px;
    }}
    
    /* Tarjeta de cada escuela/programa dentro del modal (nombre + total). */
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
      border-color: var(--azul-unad);
      box-shadow: 0 8px 16px rgba(0, 31, 63, 0.12);
      outline: none;
    }}
    .modal-item .modal-item-label {{
      font-size: 12px;
      color: var(--muted);
      line-height: 1.3;
      overflow-wrap: break-word;
    }}
    .modal-item .modal-item-value {{
      font-size: 22px;
      font-weight: 800;
      color: var(--heading);
      line-height: 1;
    }}
    .modal-empty {{
      color: var(--muted);
      font-size: 14px;
      padding: 12px 2px;
    }}
    /* Pie fijo del modal (no se desplaza) con el Total General, siempre visible aunque la cuadricula de arriba tenga scroll. */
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
    .modal-footer strong {{
      font-size: 22px;
      color: var(--heading);
    }}
    /* En moviles el modal se ancla abajo como una "hoja" deslizante en vez de flotar centrado, y la cuadricula reduce el tamano minimo de columna. */
    @media (max-width: 600px) {{
      .modal-overlay {{
        padding: 0;
        align-items: flex-end;
      }}
      .modal-box {{
        width: 100%;
        max-height: 92vh;
        border-radius: 20px 20px 0 0;
      }}
      .modal-grid {{
        grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
      }}
      /* En pantallas muy angostas el topbar puede crecer a varias lineas
         (logo + titulo + periodo + acciones); en vez de adivinar esa altura
         para el padding-top fijo del body, se deja de fijar el topbar y
         simplemente se desplaza con el resto de la pagina. */
      .topbar {{
        position: static;
      }}
      body {{
        padding-top: 0;
      }}
      .topbar-inner {{
        flex-direction: column;
        align-items: flex-start;
      }}
      .topbar-meta {{
        margin-left: 0;
        justify-content: flex-start;
        width: 100%;
      }}
    }}
    /* En pantallas medianas/tablets, el hero y el overview pasan de varias
       columnas a una sola columna apilada. */
    @media (max-width: 980px) {{
      .hero, .overview {{
        grid-template-columns: 1fr;
      }}
      .sub {{
        white-space: normal;
      }}
      .shell {{
        width: min(100% - 24px, 1360px);
      }}
      .dashboard-card {{
        padding: 20px;
        gap: 20px;
      }}
      .chart-panel, .detail-panel {{
        border-left: none;
        border-top: 1px solid var(--border);
        padding-left: 0;
        padding-top: 18px;
      }}
      .toolbar {{
        align-items: stretch;
      }}
      .menu {{
        width: 100%;
        justify-content: space-between;
      }}
      .hero {{
        grid-template-columns: 1fr;
      }}
      .hero-text {{
        align-items: center;
        text-align: center;
      }}
      .hero-metric {{
        width: 100%;
      }}
    }}

    /* ==========================================================================
       IMPRESION / EXPORTAR A PDF: oculta controles interactivos (topbar,
       filtros, botones) y expande la tabla para que quepa en hojas
       impresas, usando Ctrl/Cmd+P o el boton de imprimir de la topbar.
       ========================================================================== */
    @media print {{
      .topbar, .table-toggle, .toolbar, .filters-row, .hero-metric,
      .chart-panel, .detail-panel, .icon-btn {{
        display: none !important;
      }}
      body {{ padding-top: 0; background: #fff; }}
      .shell {{ width: 100%; margin: 0; }}
      .dashboard-card {{ box-shadow: none; border: none; padding: 0; }}
      .table-section.is-collapsed {{ display: block !important; }}
      .table-wrap {{ max-height: none !important; overflow: visible !important; }}
    }}
  </style>
  
</head>
<body>
  <!-- ============================================================
       TOPBAR: banner fijo con logo UNAD, titulo del sistema, periodo actual y contador de actualizacion (numero + fecha/hora).
       ============================================================ -->
  <div class="topbar">
    <div class="topbar-inner">
      <div class="topbar-brand">
        <img class="topbar-logo" src="https://upload.wikimedia.org/wikipedia/commons/e/e1/Logo_unad_color.png" alt="Logo UNAD">
        <div class="topbar-titles">
          <strong>Universidad Nacional Abierta y a Distancia</strong>
          <span>Sistema de seguimiento de matricula</span>
        </div>
      </div>
      <div class="topbar-meta">
        <span class="topbar-tag">Periodo {escape(periodo)}</span>
        <span class="topbar-update">
          <i class="update-dot" aria-hidden="true"></i>
          Actualizacion #{numero_actualizacion} · {fecha_actualizacion.strftime("%Y-%m-%d %H:%M:%S")}
        </span>
        <div class="topbar-actions">
          <button type="button" id="themeToggleBtn" class="icon-btn" title="Cambiar entre tema claro y oscuro" aria-label="Cambiar tema">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36A5.5 5.5 0 0 1 12 3Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
          </button>
          <button type="button" id="printBtn" class="icon-btn" title="Imprimir o guardar como PDF" aria-label="Imprimir">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M6 9V3h12v6M6 18H4a1 1 0 0 1-1-1v-5a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1h-2M6 14h12v7H6v-7Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
          </button>
        </div>
      </div>
    </div>
  </div>
  
  <div class="shell">
    <div class="dashboard-card">
    <!-- ============================================================
         RESUMEN-VIEW: hero (titulo) + overview (tarjetas y graficos).
         Se muestra como una sola vista al abrir el dashboard.
         ============================================================ -->
    <section class="resumen-view">
    <section class="hero">
      <div class="hero-text">
        <div class="eyebrow">Seguimiento de facturacion 3.0</div>
        <h1>Dashboard de estudiantes del periodo {escape(periodo)}</h1>
        <p class="sub">
          Vista ejecutiva con actualizacion automatica del estado de facturas, pagos y pendientes.
          El archivo se regenera cada {intervalo_minutos} minuto(s) cuando corre el script.
        </p>
      </div>
      <!-- Metrica hero: el unico numero que domina la jerarquia visual de
           la vista, tal como recomienda destacar UN dato por encima del
           resto en vez de dejar todas las tarjetas al mismo nivel. -->
      <div class="hero-metric" aria-label="Porcentaje de estudiantes que ya pagaron">
        <span class="hero-metric-value">{porcentaje_pagado}%</span>
        <span class="hero-metric-label">de {total} estudiantes<br>ya pagaron matrícula</span>
      </div>
    </section>

    <section class="grid overview">
      <div class="overview-left">
        <h2>Indicadores generales</h2>
        <p>Resumen del estado de facturación de los estudiantes evaluados.</p>
        <!-- 4 tarjetas clicables: al hacer clic abren el modal de desglose por escuela/programa (ver <script> mas abajo, funcion abrirModal). -->
        <div class="stats-column">
          <article class="stat pendiente" data-stat-filter="No ha generado datos" tabindex="0" role="button" aria-haspopup="dialog" title="Ver desglose por escuela/programa">
            <small>Pendientes</small>
            <strong>{pendientes}</strong>
            <span>Estudiantes sin datos generados</span>
            {spark_pendientes}
          </article>
          <article class="stat pagado" data-stat-filter="Ya pagó" tabindex="0" role="button" aria-haspopup="dialog" title="Ver desglose por escuela/programa">
            <small>Pagados</small>
            <strong>{pagados}</strong>
            <span>Facturas pagadas</span>
            {spark_pagados}
          </article>
          <article class="stat generado" data-stat-filter="Ya generó recibo" tabindex="0" role="button" aria-haspopup="dialog" title="Ver desglose por escuela/programa">
            <small>Generaron recibo</small>
            <strong>{generados}</strong>
            <span>Facturas encontradas</span>
            {spark_generados}
          </article>
          <article class="stat otro" data-stat-filter="todos" tabindex="0" role="button" aria-haspopup="dialog" title="Ver desglose por escuela/programa">
            <small>Total evaluado</small>
            <strong>{total}</strong>
            <span>Registros procesados en esta ejecucion</span>
            {spark_total}
          </article>
        </div>

        <!-- Boton que despliega/oculta la seccion de la tabla (colapsada por defecto). Logica en el <script>: toggleTableBtn. -->
        <div class="table-toggle">
          <button type="button" id="toggleTableBtn" class="table-toggle-btn" aria-expanded="false" aria-controls="tableSection">
            <span id="toggleTableLabel">Ver lista interactiva de estudiantes</span>
            <svg class="chevron" width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M4 6l4 4 4-4" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></path>
            </svg>
          </button>
        </div>
      </div>

      <!-- Grafico de torta interactivo: al hacer clic (o Enter/espacio) en una
           porcion, resalta esa porcion y muestra su detalle en el panel de la
           tercera columna. El centro siempre muestra el total general
           (logica en <script>: mostrarDetallePie / restablecerPie). -->
      <article class="chart-panel">
        <h2>Distribucion general</h2>
        <p>Grafico de torta por estado principal. Toca una porcion para ver el detalle.</p>
        <div class="chart-box">
          <svg id="pieChart" viewBox="0 0 360 280" width="100%" height="100%" aria-label="Grafico de torta interactivo"></svg>
        </div>
        <div class="legend">
          <span><i class="swatch" style="background: var(--pendiente)"></i>No ha generado datos</span>
          <span><i class="swatch" style="background: var(--pagado)"></i>Ya pagó</span>
          <span><i class="swatch" style="background: var(--generado)"></i>Ya generó recibo</span>
        </div>
      </article>

      <!-- Tercera columna: panel de detalle completo de la porcion de torta
           seleccionada (cantidad, porcentaje, desglose por condicion y por
           escuela/programa). Se llena 100% con JavaScript (mostrarDetallePie). -->
      <article class="detail-panel">
        <h2>Detalle de la selección</h2>
        <p>Toca una porción del gráfico de torta para ver aquí su información completa.</p>
        <div id="pieDetail" class="pie-detail"><span class="pie-detail-placeholder">Toca una porción de la torta para ver el detalle de ese estado.</span></div>
      </article>
    </section>
    </section>

    {tendencia_html}

    <!-- ============================================================
         TABLA INTERACTIVA (oculta por defecto: clase is-collapsed), en la parte
         inferior del dashboard, con ancho completo (fuera de las 3 columnas del
         overview) para que se muestre completa.
         Incluye buscador, selects de programa/condicion, chips de estado, resumen de resultados y la tabla de estudiantes.
         ============================================================ -->
    <section class="table-section is-collapsed" id="tableSection">
      <div class="toolbar">
        <input id="searchInput" class="search" type="search" placeholder="Buscar por documento o estudiante">
        <select id="programFilter" class="select">
          <option value="todos">Todos los programas</option>
          {options_programa}
        </select>
        <select id="conditionFilter" class="select">
          <option value="todos">Todas las condiciones</option>
          {options_condicion}
        </select>
      </div>

      <!-- Chips de filtro por estado + resumen "X visibles de Y total", en la misma linea (logica en <script>: filterButtons, renderTable). -->
      <div class="filters-row">
        <div id="filters" class="filters">
          <button class="filter-chip active" data-filter="todos">Todos</button>
          <button class="filter-chip" data-filter="No ha generado datos">Pendientes</button>
          <button class="filter-chip" data-filter="Ya pagó">Pagados</button>
          <button class="filter-chip" data-filter="Ya generó recibo">Generaron recibo</button>
        </div>
        <div id="tableSummary" class="table-summary"></div>
      </div>

      <!-- Tabla de estudiantes: el <tbody> se llena dinamicamente con JavaScript (funcion renderTable), no viene precargada en el HTML. -->
      <div class="table-wrap">
        <table>
          <colgroup>
            <col style="width: 110px">
            <col style="width: 280px">
            <col style="width: 130px">
            <col style="width: 110px">
            <col style="width: 170px">
            <col style="width: 130px">
            <col style="width: 140px">
          </colgroup>
          <thead>
            <tr>
              <th>Documento</th>
              <th>Estudiante</th>
              <th>Programa</th>
              <th>Condición</th>
              <th>Estado</th>
              <th>Consulta</th>
              <th>Gestion</th>
            </tr>
          </thead>
          <tbody id="studentsBody"></tbody>
        </table>
      </div>
      <!-- Paginacion de la tabla: evita renderizar cientos de filas de una
           vez en el DOM cuando el listado es grande (logica en <script>: renderTable / cambiarPagina). -->
      <div id="pagination" class="pagination"></div>
    </section>
    </div>
  </div>

  <!-- Pie de pagina institucional. -->
  <footer class="site-footer">
    <p>Universidad Nacional Abierta y a Distancia UNAD de Colombia — © Copyright UNAD 2026</p>
  </footer>

  <!-- ============================================================
       MODAL "Desglose por escuela/programa"
       Se abre al hacer clic en cualquiera de las 4 tarjetas de indicadores. Su contenido se genera 100% con JavaScript
       (ver funciones abrirModal / renderModalContenido).
       ============================================================ -->
  <div id="statModal" class="modal-overlay hidden" aria-hidden="true">
    <div class="modal-box" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
      <div class="modal-header">
        <h3 id="modalTitle">Desglose por escuela/programa</h3>
        <button type="button" id="modalClose" class="modal-close" aria-label="Cerrar">&times;</button>
      </div>
      <div class="modal-body">
        <p id="modalSubtitle"></p>
        <!-- Chips de condicion (Todas/Nuevo/Antiguo) generados dinamicamente
             a partir de los valores reales presentes en los datos. -->
        <div id="modalConditionFilter" class="modal-condition-filter" role="group" aria-label="Filtrar por condicion"></div>
        <!-- Cuadricula con una tarjeta por escuela/programa; cada tarjeta es
             clicable y aplica ese programa como filtro en la tabla inferior. -->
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
    // TEMA CLARO/OSCURO + IMPRIMIR
    // Se aplica antes que el resto para evitar parpadeo visual. La preferencia
    // se guarda en localStorage (archivo local en el navegador del usuario,
    // no en un servidor) y respeta prefers-color-scheme si nunca se eligio.
    // ==========================================================================
    (function inicializarTema() {{
      const guardado = localStorage.getItem("unad-dashboard-theme");
      const prefiereOscuro = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
      const inicial = guardado || (prefiereOscuro ? "dark" : "light");
      if (inicial === "dark") document.documentElement.setAttribute("data-theme", "dark");
    }})();

    document.getElementById("themeToggleBtn").addEventListener("click", () => {{
      const actual = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
      const siguiente = actual === "dark" ? "light" : "dark";
      if (siguiente === "dark") {{
        document.documentElement.setAttribute("data-theme", "dark");
      }} else {{
        document.documentElement.removeAttribute("data-theme");
      }}
      localStorage.setItem("unad-dashboard-theme", siguiente);
    }});

    document.getElementById("printBtn").addEventListener("click", () => window.print());

    // ==========================================================================
    // DATOS INICIALES
    // "registros" es la lista completa de estudiantes (viene del Python como JSON) y "summary"/"colorMap" alimentan los graficos de pastel y barras.
    // ==========================================================================
    const registros = {datos_json};
    const summary = {{
      pendientes: {pendientes},
      pagados: {pagados},
      generados: {generados}
    }};

    // Colores usados por los graficos SVG (pastel y barras) para cada estado.
    const colorMap = {{
      "No ha generado datos": "#F7941D",
      "Ya pagó": "#1E8449",
      "Ya generó recibo": "#003366"
    }};

    // --- Referencias a elementos del DOM: tabla, buscador, filtros ---
    const body = document.getElementById("studentsBody");
    const searchInput = document.getElementById("searchInput");
    const programFilter = document.getElementById("programFilter");
    const conditionFilter = document.getElementById("conditionFilter");
    const filterButtons = Array.from(document.querySelectorAll(".filter-chip"));
    const statCards = Array.from(document.querySelectorAll(".stat[data-stat-filter]"));
    const tableSummary = document.getElementById("tableSummary");
    const tableSection = document.getElementById("tableSection");
    const toggleTableBtn = document.getElementById("toggleTableBtn");
    const toggleTableLabel = document.getElementById("toggleTableLabel");
    // Filtros activos de la tabla: por estado, por programa y por condicion.
    let activeFilter = "todos";
    let activeProgram = "todos";
    let activeCondition = "todos";

    // --- Referencias a elementos del DOM: modal de desglose por escuela ---
    const modalOverlay = document.getElementById("statModal");
    const modalTitle = document.getElementById("modalTitle");
    const modalSubtitle = document.getElementById("modalSubtitle");
    const modalConditionFilter = document.getElementById("modalConditionFilter");
    const modalGrid = document.getElementById("modalGrid");
    const modalTotal = document.getElementById("modalTotal");
    const modalClose = document.getElementById("modalClose");

    // Valores unicos de "condicion" presentes en los datos (p.ej. Nuevo/Antiguo), usados para generar los chips de filtro dentro del modal.
    const condicionesUnicas = Array.from(
      new Set(registros.map((registro) => (registro.condicion || "").trim()).filter(Boolean))
    ).sort();

    // Filtros activos dentro del modal (se reinician cada vez que se abre).
    let modalFiltroActivo = "todos";
    let modalCondicionActiva = "todos";

    // Traduce el valor interno del filtro de estado a la etiqueta que se muestra en el titulo del modal (p.ej. "Ya pagó" -> "Pagados").
    const etiquetasMetrica = {{
      "No ha generado datos": "Pendientes",
      "Ya pagó": "Pagados",
      "Ya generó recibo": "Generaron recibo",
      "todos": "Total evaluado"
    }};

    // ==========================================================================
    // MOSTRAR / OCULTAR LA TABLA INTERACTIVA
    // La tabla arranca colapsada (is-collapsed). Estas funciones la muestran u ocultan y actualizan el texto/estado del boton correspondiente.
    // ==========================================================================
    function mostrarTablaInteractiva() {{
      tableSection.classList.remove("is-collapsed");
      toggleTableBtn.setAttribute("aria-expanded", "true");
      toggleTableLabel.textContent = "Ocultar lista interactiva de estudiantes";
    }}

    function ocultarTablaInteractiva() {{
      tableSection.classList.add("is-collapsed");
      toggleTableBtn.setAttribute("aria-expanded", "false");
      toggleTableLabel.textContent = "Ver lista interactiva de estudiantes";
    }}

    toggleTableBtn.addEventListener("click", () => {{
      if (tableSection.classList.contains("is-collapsed")) {{
        mostrarTablaInteractiva();
        tableSection.scrollIntoView({{ behavior: "smooth", block: "start" }});
      }} else {{
        ocultarTablaInteractiva();
      }}
    }});

    // ==========================================================================
    // FILTRADO Y RENDER DE LA TABLA DE ESTUDIANTES
    // ==========================================================================

    // Normaliza el estado de un registro a uno de los 3 estados principales (por si llegara algun valor inesperado, lo trata como "Ya pagó").
    function estadoAgrupado(estado) {{
      if (estado === "No ha generado datos" || estado === "Ya pagó" || estado === "Ya generó recibo") return estado;
      return "Ya pagó";
    }}

    // Aplica busqueda de texto + filtros de programa/condicion/estado sobre el arreglo completo de "registros" y devuelve el subconjunto visible.
    function filtrarRegistros() {{
      const term = searchInput.value.trim().toLowerCase();
      return registros.filter((registro) => {{
        const coincideBusqueda =
          registro.documento.toLowerCase().includes(term) ||
          (registro.nombre || "").toLowerCase().includes(term) ||
          registro.estado.toLowerCase().includes(term);

        if (!coincideBusqueda) return false;
        if (activeProgram !== "todos" && (registro.programa || "") !== activeProgram) return false;
        if (activeCondition !== "todos" && (registro.condicion || "") !== activeCondition) return false;
        if (activeFilter === "todos") return true;
        return estadoAgrupado(registro.estado) === activeFilter;
      }});
    }}

    // Devuelve la clase CSS del badge de color segun el estado visual
    // precalculado en Python (estado_visual).
    function badgeClass(estadoVisual) {{
      if (estadoVisual === "pendiente") return "pendiente";
      if (estadoVisual === "pagado") return "pagado";
      if (estadoVisual === "generado") return "generado";
      return "otro";
    }}

    // Vuelve a dibujar el <tbody> de la tabla con los registros filtrados y
    // actualiza el texto "X estudiante(s) visibles de Y total".
    const TAMANO_PAGINA = 50;
    let paginaActual = 1;
    const paginationEl = document.getElementById("pagination");

    function cambiarPagina(pagina) {{
      paginaActual = pagina;
      renderTable(false);
    }}

    function renderTable(reiniciarPagina = true) {{
      const items = filtrarRegistros();
      const totalPaginas = Math.max(1, Math.ceil(items.length / TAMANO_PAGINA));
      if (reiniciarPagina) paginaActual = 1;
      if (paginaActual > totalPaginas) paginaActual = totalPaginas;

      const inicio = (paginaActual - 1) * TAMANO_PAGINA;
      const itemsPagina = items.slice(inicio, inicio + TAMANO_PAGINA);

      body.innerHTML = itemsPagina.map((registro) => {{
        const puedeGestionar = registro.estado === "No ha generado datos";
        const gestionHtml = puedeGestionar
          ? `<a class="btn primary" href="${{registro.url_gestionar}}" target="_blank" rel="noopener noreferrer">Gestionar</a>`
          : `<span class="btn disabled">No aplica</span>`;

        return `
          <tr>
            <td class="cell-truncate" title="${{registro.documento || ""}}">${{registro.documento || "-"}}</td>
            <td class="cell-truncate" title="${{registro.nombre || ""}}">${{registro.nombre || "-"}}</td>
            <td class="cell-truncate" title="${{registro.programa || ""}}">${{registro.programa || "-"}}</td>
            <td class="cell-truncate" title="${{registro.condicion || ""}}">${{registro.condicion || "-"}}</td>
            <td class="cell-truncate"><span class="badge ${{badgeClass(registro.estado_visual)}}">${{registro.estado}}</span></td>
            <td>${{registro.url_consulta ? `<a class="btn primary" href="${{registro.url_consulta}}" target="_blank" rel="noopener noreferrer">Ver consulta</a>` : `<span class="muted">Sin consulta</span>`}}</td>
            <td>${{gestionHtml}}</td>
          </tr>
        `;
      }}).join("");

      if (items.length === 0) {{
        tableSummary.textContent = `Ningun estudiante coincide con los filtros actuales.`;
      }} else {{
        const desde = inicio + 1;
        const hasta = Math.min(inicio + TAMANO_PAGINA, items.length);
        tableSummary.textContent = `Mostrando ${{desde}}-${{hasta}} de ${{items.length}} estudiante(s) (de ${{registros.length}} total).`;
      }}

      // --- Controles de paginacion: Anterior, numeros (con elipsis si hay muchas), Siguiente. ---
      if (totalPaginas <= 1) {{
        paginationEl.innerHTML = "";
      }} else {{
        const botones = [];
        botones.push(`<button ${{paginaActual === 1 ? "disabled" : ""}} data-page="${{paginaActual - 1}}">‹</button>`);
        for (let p = 1; p <= totalPaginas; p++) {{
          const esBorde = p === 1 || p === totalPaginas || Math.abs(p - paginaActual) <= 1;
          if (esBorde) {{
            botones.push(`<button class="${{p === paginaActual ? "active" : ""}}" data-page="${{p}}">${{p}}</button>`);
          }} else if (Math.abs(p - paginaActual) === 2) {{
            botones.push(`<span class="muted">…</span>`);
          }}
        }}
        botones.push(`<button ${{paginaActual === totalPaginas ? "disabled" : ""}} data-page="${{paginaActual + 1}}">›</button>`);
        paginationEl.innerHTML = botones.join("");
        paginationEl.querySelectorAll("button[data-page]").forEach((btn) => {{
          btn.addEventListener("click", () => cambiarPagina(Number(btn.dataset.page)));
        }});
      }}
    }}

    // ==========================================================================
    // GRAFICO DE TORTA (interactivo)
    // Se dibuja a mano con geometria SVG (sin librerias externas), usando los conteos de "summary". polarToCartesian/piePath son helpers de
    // trigonometria para calcular las porciones del pastel.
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
    const totalGeneral = summary.pendientes + summary.pagados + summary.generados;

    // Dibuja el grafico de torta (Pendientes/Pagados/Generaron) con el total
    // en el centro. Cada porcion queda marcada con data-label/data-value/
    // data-porcentaje para poder mostrar su detalle al hacer clic.
    function renderPieChart() {{
      const entries = [
        ["No ha generado datos", summary.pendientes],
        ["Ya pagó", summary.pagados],
        ["Ya generó recibo", summary.generados]
      ];
      const total = totalGeneral || 1;
      let current = 0;
      let paths = "";

      entries.forEach(([label, value]) => {{
        if (!value) return;
        const angle = (value / total) * 360;
        const path = piePath(145, 140, 98, current, current + angle);
        const porcentaje = ((value / total) * 100).toFixed(1);
        paths += `<path class="pie-slice" tabindex="0" role="button" data-label="${{label}}" data-value="${{value}}" data-porcentaje="${{porcentaje}}" aria-label="${{label}}: ${{value}} estudiantes" d="${{path}}" fill="${{colorMap[label]}}" stroke="#fbfcfe" stroke-width="3"></path>`;
        current += angle;
      }});

      pieChartEl.innerHTML = `
        ${{paths}}
        <circle id="pieCenterCircle" cx="145" cy="140" r="48" fill="#fbfcfe" role="button" tabindex="0" aria-label="Ver el total general"></circle>
        <text id="pieCenterValue" x="145" y="132" text-anchor="middle" font-size="34" font-weight="700" fill="#172233">${{total}}</text>
        <text id="pieCenterLabel" x="145" y="157" text-anchor="middle" font-size="12" fill="#5b6b80">estudiantes</text>
      `;
    }}

    // Marca como activa la porcion seleccionada y muestra su detalle en el
    // panel lateral. El centro de la torta NO cambia: siempre muestra el
    // total general de estudiantes.
    function mostrarDetallePie(slice) {{
      const label = slice.dataset.label;
      const value = Number(slice.dataset.value);
      const porcentaje = slice.dataset.porcentaje;
      const color = colorMap[label] || "#5b6b80";

      pieChartEl.querySelectorAll(".pie-slice").forEach((el) => el.classList.remove("is-active"));
      slice.classList.add("is-active");

      if (!pieDetailEl) return;

      // Desglose por condicion (Nuevo/Antiguo/etc) dentro de este estado.
      const conteosCondicion = {{}};
      registros.forEach((registro) => {{
        if (estadoAgrupado(registro.estado) !== label) return;
        const clave = (registro.condicion || "").trim() || "Sin condición";
        conteosCondicion[clave] = (conteosCondicion[clave] || 0) + 1;
      }});
      const filasCondicion = Object.entries(conteosCondicion).sort((a, b) => b[1] - a[1]);
      const condicionHtml = filasCondicion.length
        ? `<div class="pie-detail-chips">${{filasCondicion.map(([cond, cant]) => `<span class="pie-detail-chip">${{cond}}: <strong>${{cant}}</strong></span>`).join("")}}</div>`
        : "";

      // Desglose por escuela/programa dentro de este estado (top 8, ordenado de mayor a menor).
      const conteosPrograma = calcularDesglosePorPrograma(label, "todos");
      const filasPrograma = Object.entries(conteosPrograma).sort((a, b) => b[1] - a[1]);
      const topProgramas = filasPrograma.slice(0, 8);
      const restoProgramas = filasPrograma.length - topProgramas.length;
      const filasProgramaHtml = topProgramas.length
        ? topProgramas.map(([programa, cantidad]) => {{
            const pctPrograma = value ? ((cantidad / value) * 100).toFixed(1) : "0.0";
            const etiquetaPrograma = programa || "Sin escuela/programa";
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
        : `<p class="pie-detail-empty">Sin registros para este estado.</p>`;
      const masProgramasHtml = restoProgramas > 0
        ? `<p class="pie-detail-more">+ ${{restoProgramas}} escuela(s)/programa(s) más.</p>`
        : "";

      pieDetailEl.innerHTML = `
        <div class="pie-detail-header">
          <span class="pie-detail-label"><i class="swatch" style="background:${{color}}"></i>${{label}}</span>
          <span class="pie-detail-value">${{value}}</span>
          <span class="pie-detail-percent">${{porcentaje}}% del total evaluado</span>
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

    // Quita la seleccion y vuelve a mostrar el mensaje de ayuda en el panel
    // lateral (se usa al hacer clic de nuevo sobre la porcion activa, o en
    // el circulo central). El total del centro nunca cambia.
    function restablecerPie() {{
      pieChartEl.querySelectorAll(".pie-slice").forEach((el) => el.classList.remove("is-active"));

      if (pieDetailEl) {{
        pieDetailEl.innerHTML = `<span class="pie-detail-placeholder">Toca una porción de la torta para ver el detalle de ese estado.</span>`;
        pieDetailEl.classList.remove("has-selection");
      }}
    }}

    // Clic o teclado (Enter/espacio) sobre una porcion de la torta, o sobre
    // el circulo central para volver al total general.
    pieChartEl.addEventListener("click", (event) => {{
      const slice = event.target.closest(".pie-slice");
      if (slice) {{
        if (slice.classList.contains("is-active")) {{
          restablecerPie();
        }} else {{
          mostrarDetallePie(slice);
        }}
        return;
      }}
      if (event.target.closest("#pieCenterCircle")) {{
        restablecerPie();
      }}
    }});
    pieChartEl.addEventListener("keydown", (event) => {{
      if (event.key !== "Enter" && event.key !== " ") return;
      const slice = event.target.closest(".pie-slice");
      if (slice) {{
        event.preventDefault();
        if (slice.classList.contains("is-active")) {{
          restablecerPie();
        }} else {{
          mostrarDetallePie(slice);
        }}
        return;
      }}
      if (event.target.closest("#pieCenterCircle")) {{
        event.preventDefault();
        restablecerPie();
      }}
    }});

    // Boton "Ver estos estudiantes en la tabla" dentro del panel de detalle
    // (columna 3): filtra la tabla por el estado seleccionado en la torta,
    // la despliega si estaba oculta y hace scroll hasta ella.
    pieDetailEl.addEventListener("click", (event) => {{
      const boton = event.target.closest("#pieDetailVerTabla");
      if (!boton) return;
      const estado = decodeURIComponent(boton.dataset.estado || "todos");
      setActiveFilter(estado);
      mostrarTablaInteractiva();
      tableSection.scrollIntoView({{ behavior: "smooth", block: "start" }});
    }});

    // ==========================================================================
    // MODAL "Desglose por escuela/programa"
    // Se abre al hacer clic en una tarjeta de indicador (Pendientes/Pagados/Generaron recibo/Total). Agrupa los registros filtrados por escuela y
    // permite refinar por condicion (Nuevo/Antiguo) con los chips.
    // ==========================================================================

    // Cuenta cuantos registros hay por escuela/programa, aplicando el filtro de estado (filtro) y el de condicion actualmente activos en el modal.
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

    // Dibuja los chips "Todas las condiciones / Nuevo / Antiguo" (los valores salen de condicionesUnicas) y marca como activo el seleccionado.
    function renderModalCondicionChips() {{
      const opciones = ["todos", ...condicionesUnicas];
      modalConditionFilter.innerHTML = opciones.map((valor) => `
        <button type="button" class="modal-chip${{valor === modalCondicionActiva ? " active" : ""}}" data-condicion="${{valor}}">
          ${{valor === "todos" ? "Todas las condiciones" : valor}}
        </button>
      `).join("");
    }}

    // Recalcula y pinta el titulo, subtitulo, la cuadricula de escuelas y el Total General del modal, segun modalFiltroActivo + modalCondicionActiva.
    function renderModalContenido() {{
      const etiqueta = etiquetasMetrica[modalFiltroActivo] || modalFiltroActivo;
      const conteos = calcularDesglosePorPrograma(modalFiltroActivo, modalCondicionActiva);
      const filas = Object.entries(conteos).sort((a, b) => b[1] - a[1]);
      const total = filas.reduce((acc, [, valor]) => acc + valor, 0);
      const sufijoCondicion = modalCondicionActiva === "todos" ? "" : ` · Condicion: ${{modalCondicionActiva}}`;

      modalTitle.textContent = `Desglose por escuela/programa — ${{etiqueta}}`;
      modalSubtitle.textContent = `Distribucion de "${{etiqueta}}"${{sufijoCondicion}} agrupada por escuela/programa. Haz clic en una escuela/programa para filtrar la tabla.`;
      modalGrid.innerHTML = filas.length
        ? filas.map(([clave, valor]) => {{
            const etiquetaPrograma = clave || "Sin escuela/programa";
            const esClicable = Boolean(clave);
            return `
              <div class="modal-item${{esClicable ? " modal-item-clickable" : ""}}" data-programa="${{encodeURIComponent(clave)}}"${{esClicable ? ' role="button" tabindex="0"' : ""}} title="${{esClicable ? "Filtrar la tabla por esta escuela/programa" : ""}}">
                <span class="modal-item-label">${{etiquetaPrograma}}</span>
                <span class="modal-item-value">${{valor}}</span>
              </div>
            `;
          }}).join("")
        : `<div class="modal-empty">Sin registros para esta categoria.</div>`;
      modalTotal.textContent = total;
    }}

    // Abre el modal para la metrica indicada (p.ej. "Ya pagó"), reinicia el filtro de condicion a "todos" y dispara la animacion de entrada.
    function abrirModal(filtro) {{
      modalFiltroActivo = filtro;
      modalCondicionActiva = "todos";
      renderModalCondicionChips();
      renderModalContenido();

      modalOverlay.classList.remove("hidden");
      modalOverlay.setAttribute("aria-hidden", "false");
      requestAnimationFrame(() => modalOverlay.classList.add("is-open"));
    }}

    // Cierra el modal con animacion de salida (espera a que termine la transicion CSS antes de aplicar "hidden" con display:none).
    function cerrarModal() {{
      modalOverlay.classList.remove("is-open");
      modalOverlay.setAttribute("aria-hidden", "true");
      setTimeout(() => {{
        if (!modalOverlay.classList.contains("is-open")) {{
          modalOverlay.classList.add("hidden");
        }}
      }}, 220);
    }}

    // Cerrar el modal: boton X, clic fuera de la caja, o tecla Escape.
    modalClose.addEventListener("click", cerrarModal);
    modalOverlay.addEventListener("click", (event) => {{
      if (event.target === modalOverlay) cerrarModal();
    }});
    document.addEventListener("keydown", (event) => {{
      if (event.key === "Escape" && modalOverlay.classList.contains("is-open")) cerrarModal();
    }});
    
    // Clic en un chip de condicion: cambia el filtro y vuelve a pintar el modal.
    modalConditionFilter.addEventListener("click", (event) => {{
      const boton = event.target.closest(".modal-chip");
      if (!boton) return;
      modalCondicionActiva = boton.dataset.condicion;
      renderModalCondicionChips();
      renderModalContenido();
    }});

    // Al hacer clic en una escuela/programa dentro del modal: aplica ese
    // programa (y la condicion activa, si hay una) como filtro de la tabla,
    // cierra el modal, despliega la tabla si estaba oculta y hace scroll
    // hasta ella para mostrar el resultado filtrado.
    function aplicarFiltroDesdeModal(programaCodificado) {{
      const programa = decodeURIComponent(programaCodificado || "");
      if (!programa) return;

      programFilter.value = programa;
      activeProgram = programFilter.value === programa ? programa : "todos";

      if (modalCondicionActiva !== "todos") {{
        conditionFilter.value = modalCondicionActiva;
        activeCondition = conditionFilter.value === modalCondicionActiva ? modalCondicionActiva : "todos";
      }}

      cerrarModal();
      setActiveFilter(modalFiltroActivo);
      mostrarTablaInteractiva();

      tableSection.scrollIntoView({{ behavior: "smooth", block: "start" }});
    }}

    // Clic o teclado (Enter/espacio) sobre una tarjeta de escuela/programa.
    modalGrid.addEventListener("click", (event) => {{
      const item = event.target.closest(".modal-item-clickable");
      if (!item) return;
      aplicarFiltroDesdeModal(item.dataset.programa);
    }});
    modalGrid.addEventListener("keydown", (event) => {{
      if (event.key !== "Enter" && event.key !== " ") return;
      const item = event.target.closest(".modal-item-clickable");
      if (!item) return;
      event.preventDefault();
      aplicarFiltroDesdeModal(item.dataset.programa);
    }});

    // ==========================================================================
    // FILTROS DE LA TABLA Y EVENTOS DE INTERACCION
    // ==========================================================================

    // Cambia el filtro de estado activo (Todos/Pendientes/Pagados/Generaron),
    // resalta el chip y la tarjeta correspondientes, y vuelve a pintar la tabla.
    function setActiveFilter(filter) {{
      activeFilter = filter;
      filterButtons.forEach((item) => item.classList.toggle("active", item.dataset.filter === filter));
      statCards.forEach((item) => item.classList.toggle("active", item.dataset.statFilter === filter));
      renderTable();
    }}

    // Clic en los chips "Todos/Pendientes/Pagados/Generaron recibo".
    filterButtons.forEach((button) => {{
      button.addEventListener("click", () => {{
        setActiveFilter(button.dataset.filter);
      }});
    }});

    // Clic (o teclado) en una tarjeta de indicador: filtra la tabla por ese
    // estado Y ademas abre el modal de desglose por escuela/programa.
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

    // Buscador de texto y selects de programa/condicion: cada cambio vuelve
    // a filtrar y redibujar la tabla.
    searchInput.addEventListener("input", renderTable);
    programFilter.addEventListener("change", () => {{
      activeProgram = programFilter.value;
      renderTable();
    }});
    conditionFilter.addEventListener("change", () => {{
      activeCondition = conditionFilter.value;
      renderTable();
    }});

    // ==========================================================================
    // INICIALIZACION: se ejecuta una vez al cargar la pagina, dibuja el grafico de torta, deja "Todos" como filtro activo y pinta la tabla por
    // primera vez (aunque la seccion siga colapsada hasta que el usuario la abra).
    // ==========================================================================
    renderPieChart();
    setActiveFilter("todos");
    renderTable();
  </script>
</body>
</html>
"""

    # Guarda el HTML gigante en disco, tal cual, en la ruta que eligio el usuario.
    if progreso:
        progreso.actualizar(len(registros), "Generando HTML para dashboard", f"Actualizando {Path(ruta_html).name}...")
    Path(ruta_html).write_text(html, encoding="utf-8")
    print(f"Dashboard HTML actualizado en: {ruta_html}")

