import io
import os
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from qr_pay import download_vietqr_png


def _money(value):
    try:
        return f"{float(value):,.0f} đ".replace(",", ".")
    except Exception:
        return "0 đ"


def _register_fonts():
    regular_candidates = [
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ]
    bold_candidates = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\calibrib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ]
    regular = next((p for p in regular_candidates if os.path.exists(p)), None)
    bold = next((p for p in bold_candidates if os.path.exists(p)), None)
    if regular:
        if "InvoiceFont" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("InvoiceFont", regular))
        if "InvoiceFontBold" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("InvoiceFontBold", bold or regular))
        return "InvoiceFont", "InvoiceFontBold"
    return "Helvetica", "Helvetica-Bold"


def export_invoice_pdf(payload, output_path):
    """Create an A4 invoice. If payment settings are present, embed a VietQR payment code."""
    font, font_bold = _register_fonts()
    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=13 * mm,
        bottomMargin=13 * mm,
        title=f"Hóa đơn {payload.get('room_code', '')} {payload.get('month', '')}",
        author=payload.get("property_name", "Quản lý nhà trọ"),
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "InvoiceTitle", parent=styles["Title"], fontName=font_bold, fontSize=18,
        leading=22, alignment=TA_CENTER, textColor=colors.HexColor("#315EFB"), spaceAfter=5,
    )
    property_style = ParagraphStyle(
        "Property", parent=styles["Heading2"], fontName=font_bold, fontSize=13,
        leading=16, alignment=TA_CENTER, textColor=colors.HexColor("#152238"), spaceAfter=2,
    )
    normal = ParagraphStyle(
        "InvoiceNormal", parent=styles["BodyText"], fontName=font, fontSize=9.4,
        leading=13, textColor=colors.HexColor("#27364A"),
    )
    small = ParagraphStyle(
        "InvoiceSmall", parent=normal, fontSize=8.4, leading=11, textColor=colors.HexColor("#718096"),
    )
    right_bold = ParagraphStyle("RightBold", parent=normal, fontName=font_bold, alignment=TA_RIGHT)
    center_small = ParagraphStyle("CenterSmall", parent=small, alignment=TA_CENTER)

    story = []
    story.append(Paragraph(str(payload.get("property_name") or "NHÀ TRỌ"), property_style))
    if payload.get("owner_phone"):
        story.append(Paragraph(f"Điện thoại: {payload['owner_phone']}", center_small))
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(f"HÓA ĐƠN TIỀN TRỌ - THÁNG {payload.get('month', '')}", title_style))
    story.append(Spacer(1, 2 * mm))

    info_data = [
        [Paragraph("Khu / dãy", normal), Paragraph(str(payload.get("building_name") or "-"), normal),
         Paragraph("Phòng", normal), Paragraph(f"{payload.get('room_code','')} - {payload.get('room_name','')}", normal)],
        [Paragraph("Người thuê", normal), Paragraph(str(payload.get("tenant_names") or "-"), normal),
         Paragraph("Trạng thái", normal), Paragraph(str(payload.get("status") or "-"), normal)],
    ]
    info = Table(info_data, colWidths=[25 * mm, 58 * mm, 22 * mm, 57 * mm])
    info.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F6F8FC")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F6F8FC")),
        ("BOX", (0, 0), (-1, -1), 0.45, colors.HexColor("#E2E8F0")),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#EDF1F7")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(info)
    story.append(Spacer(1, 5 * mm))

    rows = [[
        Paragraph("Nội dung", ParagraphStyle("th1", parent=normal, fontName=font_bold)),
        Paragraph("Chi tiết", ParagraphStyle("th2", parent=normal, fontName=font_bold)),
        Paragraph("Thành tiền", ParagraphStyle("th3", parent=normal, fontName=font_bold, alignment=TA_RIGHT)),
    ]]
    rows.append([Paragraph("Tiền nhà", normal), Paragraph("Tiền thuê phòng theo tháng", normal), Paragraph(_money(payload.get("rent", 0)), right_bold)])
    rows.append([
        Paragraph("Tiền điện", normal),
        Paragraph(f"{payload.get('electricity_units',0):g} kWh × {_money(payload.get('electricity_rate',0))}", normal),
        Paragraph(_money(payload.get("electricity_amount", 0)), right_bold),
    ])
    rows.append([
        Paragraph("Tiền nước", normal),
        Paragraph(f"{payload.get('water_units',0):g} m³ × {_money(payload.get('water_rate',0))}", normal),
        Paragraph(_money(payload.get("water_amount", 0)), right_bold),
    ])
    for item in payload.get("cost_items") or []:
        rows.append([
            Paragraph(str(item.get("name") or "Chi phí khác"), normal),
            Paragraph(str(item.get("kind") or "Chi phí"), small),
            Paragraph(_money(item.get("amount", 0)), right_bold),
        ])
    rows.append([
        Paragraph("TỔNG CỘNG", ParagraphStyle("total_label", parent=normal, fontName=font_bold, fontSize=11)),
        "",
        Paragraph(_money(payload.get("total", 0)), ParagraphStyle("total_money", parent=right_bold, fontSize=12.5, textColor=colors.HexColor("#315EFB"))),
    ])

    detail = Table(rows, colWidths=[47 * mm, 75 * mm, 40 * mm], repeatRows=1)
    detail.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF4FF")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#294A8A")),
        ("BOX", (0, 0), (-1, -2), 0.45, colors.HexColor("#E2E8F0")),
        ("INNERGRID", (0, 0), (-1, -2), 0.3, colors.HexColor("#EDF1F7")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F6F9FF")),
        ("LINEABOVE", (0, -1), (-1, -1), 1.1, colors.HexColor("#315EFB")),
        ("SPAN", (0, -1), (1, -1)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(detail)

    payment = payload.get("payment") or {}
    has_payment = bool(payment.get("bank_bin") and payment.get("account_no"))
    if has_payment:
        story.append(Spacer(1, 5 * mm))
        qr_flowable = None
        try:
            qr_bytes = download_vietqr_png(payment, payload.get("total", 0), timeout=8)
            if qr_bytes:
                qr_flowable = Image(io.BytesIO(qr_bytes), width=38 * mm, height=38 * mm)
        except Exception:
            qr_flowable = None

        note = str(payment.get("note") or "")
        bank_name = str(payment.get("bank_name") or payment.get("bank_bin") or "")
        account_no = str(payment.get("account_no") or "")
        account_name = str(payment.get("account_name") or "")
        pay_text = [
            Paragraph("THANH TOÁN CHUYỂN KHOẢN", ParagraphStyle("pay_title", parent=normal, fontName=font_bold, fontSize=11, textColor=colors.HexColor("#234FC7"))),
            Spacer(1, 2 * mm),
            Paragraph(f"Ngân hàng: <b>{bank_name}</b>", normal),
            Paragraph(f"Số tài khoản: <b>{account_no}</b>", normal),
        ]
        if account_name:
            pay_text.append(Paragraph(f"Chủ tài khoản: <b>{account_name}</b>", normal))
        pay_text += [
            Paragraph(f"Số tiền: <b>{_money(payload.get('total', 0))}</b>", normal),
            Paragraph(f"Nội dung: <b>{note}</b>", normal),
            Spacer(1, 1.5 * mm),
            Paragraph("Quét mã bằng ứng dụng ngân hàng để điền sẵn thông tin chuyển khoản.", small),
        ]
        left = Table([[x] for x in pay_text], colWidths=[105 * mm])
        left.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
        right = qr_flowable if qr_flowable else Paragraph("Không tải được QR khi xuất PDF.<br/>Vẫn có thể chuyển khoản theo thông tin bên trái.", center_small)
        payment_box = Table([[left, right]], colWidths=[112 * mm, 50 * mm])
        payment_box.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#DCE6FB")),
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7FAFF")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(payment_box)

    story.append(Spacer(1, 5 * mm))
    created = payload.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M")
    paid = payload.get("paid_at") or "Chưa thanh toán"
    footer = Table([
        [Paragraph(f"Ngày tạo: {created}", small), Paragraph(f"Thanh toán: {paid}", small)],
        [Paragraph("Cảm ơn bạn đã thanh toán đúng hạn.", small), Paragraph("", small)],
    ], colWidths=[81 * mm, 81 * mm])
    footer.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(footer)

    doc.build(story)
    return output_path
