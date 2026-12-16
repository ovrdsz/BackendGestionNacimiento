import io
from xml.sax.saxutils import escape
from datetime import datetime
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
from django.utils import timezone

from .models import Ticket, TicketActuacion, EstadoTicket


def generar_pdf_listado_tickets(tickets_qs, usuario_solicitante, filtros_texto: str = "") -> bytes:
    """
    Genera un informe ejecutivo en PDF de tickets de fiscalización en formato horizontal (landscape).
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'TituloMunicipal',
        parent=styles['Heading1'],
        fontName='Helvetica-Bold',
        fontSize=15,
        leading=18,
        textColor=colors.HexColor('#0F172A'),
    )
    subtitle_style = ParagraphStyle(
        'SubtituloMunicipal',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=10,
        leading=13,
        textColor=colors.HexColor('#475569'),
    )
    cell_style = ParagraphStyle(
        'CeldaTabla',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=10,
        textColor=colors.HexColor('#1E293B'),
    )
    cell_bold_style = ParagraphStyle(
        'CeldaTablaBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8,
        leading=10,
        textColor=colors.HexColor('#1E293B'),
    )
    header_style = ParagraphStyle(
        'HeaderTabla',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8,
        leading=10,
        textColor=colors.white,
    )

    elementos = []

    # Encabezado institucional
    elementos.append(Paragraph("ILUSTRE MUNICIPALIDAD DE NACIMIENTO", subtitle_style))
    elementos.append(Paragraph("Plataforma de Fiscalización Técnica de Contratos", subtitle_style))
    elementos.append(Spacer(1, 4))
    elementos.append(Paragraph("INFORME DE OBSERVACIONES Y TICKETS DE FISCALIZACIÓN", title_style))
    elementos.append(Spacer(1, 4))

    fecha_hora = timezone.localtime().strftime("%d-%m-%Y %H:%M")
    solicitante_info = (
        f"Emitido el: {fecha_hora} | Solicitado por: "
        f"{escape(str(usuario_solicitante.nombre))} ({escape(str(usuario_solicitante.email))})"
    )
    if filtros_texto:
        solicitante_info += f" | Filtros: {escape(str(filtros_texto))}"
    elementos.append(Paragraph(solicitante_info, subtitle_style))
    elementos.append(Spacer(1, 10))

    # Resumen rápido de conteos
    total = tickets_qs.count()
    abiertos = tickets_qs.filter(estado=EstadoTicket.ABIERTO).count()
    respondidos = tickets_qs.filter(estado=EstadoTicket.RESPONDIDO).count()
    vencidos = tickets_qs.filter(estado=EstadoTicket.VENCIDO).count()
    subsanados = tickets_qs.filter(estado=EstadoTicket.SUBSANADO_CONFORME).count()
    cerrados = tickets_qs.filter(estado=EstadoTicket.CERRADO).count()

    resumen_data = [
        [
            Paragraph(f"<b>Total:</b> {total}", cell_style),
            Paragraph(f"<b>Abiertos:</b> {abiertos}", cell_style),
            Paragraph(f"<b>Respondidos:</b> {respondidos}", cell_style),
            Paragraph(f"<b>Vencidos:</b> {vencidos}", cell_style),
            Paragraph(f"<b>Subsanados:</b> {subsanados}", cell_style),
            Paragraph(f"<b>Cerrados:</b> {cerrados}", cell_style),
        ]
    ]
    t_resumen = Table(resumen_data, colWidths=[120, 120, 120, 120, 120, 120])
    t_resumen.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F1F5F9')),
        ('PADDING', (0, 0), (-1, -1), 6),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('LINEBELOW', (0, 0), (-1, -1), 1, colors.HexColor('#CBD5E1')),
    ]))
    elementos.append(t_resumen)
    elementos.append(Spacer(1, 14))

    # Tabla de listado de tickets
    table_data = [
        [
            Paragraph("CÓDIGO", header_style),
            Paragraph("FECHA OBS.", header_style),
            Paragraph("EMPRESA", header_style),
            Paragraph("ÁREA", header_style),
            Paragraph("PRIORIDAD", header_style),
            Paragraph("ESTADO", header_style),
            Paragraph("VENCIMIENTO", header_style),
            Paragraph("DESCRIPCIÓN", header_style),
        ]
    ]

    for t in tickets_qs[:150]:
        desc_corta = (t.descripcion[:65] + '...') if len(t.descripcion) > 65 else t.descripcion
        table_data.append([
            Paragraph(escape(t.codigo), cell_bold_style),
            Paragraph(t.fecha_observacion.strftime('%d-%m-%Y'), cell_style),
            Paragraph(escape(t.empresa.nombre), cell_style),
            Paragraph(escape(t.area.nombre), cell_style),
            Paragraph(escape(t.prioridad.nombre), cell_style),
            Paragraph(escape(t.get_estado_display()), cell_style),
            Paragraph(t.fecha_vencimiento.strftime('%d-%m-%Y'), cell_style),
            Paragraph(escape(desc_corta), cell_style),
        ])

    col_widths = [80, 65, 140, 95, 65, 90, 70, 135]
    tabla_tickets = Table(table_data, colWidths=col_widths, repeatRows=1)
    tabla_tickets.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E293B')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('PADDING', (0, 0), (-1, -1), 4),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
    ]))
    elementos.append(tabla_tickets)

    elementos.append(Spacer(1, 15))
    elementos.append(Paragraph("Documento generado automáticamente por la Plataforma de Fiscalización de la Ilustre Municipalidad de Nacimiento.", subtitle_style))

    doc.build(elementos)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf


def generar_pdf_timeline_ticket(ticket: Ticket, usuario_solicitante) -> bytes:
    """
    Genera el expediente / ficha completa de un ticket con su bitácora cronológica inmutable en PDF.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=40,
        rightMargin=40,
        topMargin=40,
        bottomMargin=40,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'TituloTicket',
        parent=styles['Heading1'],
        fontName='Helvetica-Bold',
        fontSize=16,
        leading=20,
        textColor=colors.HexColor('#0F172A'),
    )
    section_style = ParagraphStyle(
        'Seccion',
        parent=styles['Heading2'],
        fontName='Helvetica-Bold',
        fontSize=12,
        leading=15,
        textColor=colors.HexColor('#1E3A8A'),
    )
    body_style = ParagraphStyle(
        'Cuerpo',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9,
        leading=12,
        textColor=colors.HexColor('#1E293B'),
    )
    body_bold = ParagraphStyle(
        'CuerpoBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12,
        textColor=colors.HexColor('#1E293B'),
    )
    meta_style = ParagraphStyle(
        'Meta',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=11,
        textColor=colors.HexColor('#64748B'),
    )

    elementos = []

    # Encabezado
    elementos.append(Paragraph("ILUSTRE MUNICIPALIDAD DE NACIMIENTO", meta_style))
    elementos.append(Paragraph("EXPEDIENTE DE FISCALIZACIÓN TÉCNICA", meta_style))
    elementos.append(Spacer(1, 4))
    elementos.append(Paragraph(f"TICKET N° {escape(ticket.codigo)}", title_style))
    elementos.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor('#1E3A8A'), spaceAfter=12))

    # Ficha de antecedentes del ticket
    ficha_data = [
        [Paragraph("<b>Empresa Fiscalizada:</b>", body_style), Paragraph(escape(ticket.empresa.nombre), body_style),
         Paragraph("<b>RUT:</b>", body_style), Paragraph(escape(ticket.empresa.rut), body_style)],
        [Paragraph("<b>Área Responsable:</b>", body_style), Paragraph(escape(ticket.area.nombre), body_style),
         Paragraph("<b>Prioridad:</b>", body_style), Paragraph(escape(f"{ticket.prioridad.nombre} ({ticket.plazo_dias_habiles} días)"), body_style)],
        [Paragraph("<b>Supervisores actuales de la empresa:</b>", body_style), Paragraph(', '.join(escape(s.usuario.nombre) for s in ticket.empresa.supervisores_activos) or 'Sin supervisores activos', body_style),
         Paragraph("<b>Estado Actual:</b>", body_style), Paragraph(f"<b>{escape(ticket.get_estado_display())}</b>", body_style)],
        [Paragraph("<b>Fecha Observación:</b>", body_style), Paragraph(ticket.fecha_observacion.strftime('%d-%m-%Y'), body_style),
         Paragraph("<b>Fecha Vencimiento:</b>", body_style), Paragraph(ticket.fecha_vencimiento.strftime('%d-%m-%Y'), body_style)],
        [Paragraph("<b>Ubicación / Sector:</b>", body_style), Paragraph(escape(f"{ticket.sector or ''} {ticket.direccion or ''}".strip() or "—"), body_style),
         Paragraph("<b>Contrato:</b>", body_style), Paragraph(escape(ticket.contrato.codigo if ticket.contrato else "Sin contrato asociado"), body_style)],
    ]
    t_ficha = Table(ficha_data, colWidths=[120, 160, 110, 140])
    t_ficha.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
        ('PADDING', (0, 0), (-1, -1), 4),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
    ]))
    elementos.append(t_ficha)
    elementos.append(Spacer(1, 10))

    # Descripción de la observación
    elementos.append(Paragraph("<b>Descripción de la Observación:</b>", body_bold))
    elementos.append(Paragraph(escape(ticket.descripcion or ''), body_style))
    elementos.append(Spacer(1, 14))

    # Bitácora cronológica inmutable
    elementos.append(Paragraph("HISTORIAL DE ACTUACIONES Y BITÁCORA", section_style))
    elementos.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor('#CBD5E1'), spaceAfter=8))

    actuaciones = ticket.actuaciones.all().order_by('created_at')
    if not actuaciones.exists():
        elementos.append(Paragraph("No existen actuaciones registradas.", meta_style))
    else:
        for act in actuaciones:
            fecha_act = timezone.localtime(act.created_at).strftime("%d-%m-%Y %H:%M")
            autor_nombre = act.usuario.nombre if act.usuario else "Sistema Automático"
            rol_desc = "Empresa" if act.usuario and act.usuario.rol == 'supervisor_empresa' else "Municipal"

            act_header = (
                f"<b>[{escape(act.get_tipo_display().upper())}]</b> · {fecha_act} — "
                f"Autor: {escape(autor_nombre)} ({rol_desc}) · Ciclo: {act.ciclo}"
            )
            elementos.append(Paragraph(act_header, body_bold))

            if act.estado_anterior or act.estado_nuevo:
                transicion = (
                    f"Cambio de estado: {escape(act.estado_anterior or '—')} ➔ "
                    f"{escape(act.estado_nuevo or '—')}"
                )
                elementos.append(Paragraph(f"<i>{transicion}</i>", meta_style))

            if act.contenido:
                elementos.append(Paragraph(escape(act.contenido), body_style))

            # Adjuntos vinculados a esta actuación
            adjuntos_act = act.adjuntos.all()
            if adjuntos_act.exists():
                adj_nombres = ", ".join(escape(adj.nombre_archivo) for adj in adjuntos_act)
                elementos.append(Paragraph(f"<b>Evidencias adjuntas:</b> {adj_nombres}", meta_style))

            elementos.append(Spacer(1, 8))

    # Constancia de conformidad o cierre si existe
    if ticket.fecha_subsanado or ticket.fecha_cierre:
        elementos.append(Spacer(1, 10))
        elementos.append(Paragraph("CONSTANCIA DE CONFORMIDAD Y CIERRE", section_style))
        elementos.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor('#CBD5E1'), spaceAfter=8))

        cierre_info = []
        if ticket.fecha_subsanado:
            f_sub = timezone.localtime(ticket.fecha_subsanado).strftime("%d-%m-%Y %H:%M")
            u_sub = ticket.subsanado_por.nombre if ticket.subsanado_por else "Funcionario Municipal"
            cierre_info.append(f"<b>Conformidad Técnica Otorgada:</b> {f_sub} por {escape(u_sub)}")
        if ticket.fecha_cierre:
            f_cie = timezone.localtime(ticket.fecha_cierre).strftime("%d-%m-%Y %H:%M")
            u_cie = ticket.cerrado_por.nombre if ticket.cerrado_por else "Funcionario Municipal"
            cierre_info.append(f"<b>Cierre Formal:</b> {f_cie} por {escape(u_cie)}")
            if ticket.comentario_cierre:
                cierre_info.append(f"<b>Comentario final:</b> {escape(ticket.comentario_cierre)}")

        for c_line in cierre_info:
            elementos.append(Paragraph(c_line, body_style))

    elementos.append(Spacer(1, 20))
    elementos.append(Paragraph(
        f"Expediente emitido el {timezone.localtime().strftime('%d-%m-%Y %H:%M')} por "
        f"{escape(str(usuario_solicitante.nombre))}.",
        meta_style,
    ))

    doc.build(elementos)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf

