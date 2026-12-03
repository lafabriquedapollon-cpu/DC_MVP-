# -*- coding: utf-8 -*-
import os
import re
from copy import deepcopy
from datetime import datetime, date
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A5
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Flowable
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_JUSTIFY, TA_LEFT

from backend.services.base_template import BaseTemplate, NAVY_BLUE, PageCounter
from backend.services.certificate_signer_policy import resolve_certificate_signer_name
from backend.services.generators.document_layout_safety import join_unbreakable

# Nombres en toutes lettres jusqu'à 31 (plage cliniquement pertinente)
_DAYS_WORDS = {
    1: 'un', 2: 'deux', 3: 'trois', 4: 'quatre', 5: 'cinq',
    6: 'six', 7: 'sept', 8: 'huit', 9: 'neuf', 10: 'dix',
    11: 'onze', 12: 'douze', 13: 'treize', 14: 'quatorze', 15: 'quinze',
    16: 'seize', 17: 'dix-sept', 18: 'dix-huit', 19: 'dix-neuf', 20: 'vingt',
    21: 'vingt-et-un', 22: 'vingt-deux', 23: 'vingt-trois', 24: 'vingt-quatre',
    25: 'vingt-cinq', 26: 'vingt-six', 27: 'vingt-sept', 28: 'vingt-huit',
    29: 'vingt-neuf', 30: 'trente', 31: 'trente-et-un',
}


SIGNATURE_LABEL = 'Signature manuscrite du praticien'
CERTIFICATE_REASON_WORK_STOP = 'Arrêt de travail'
CERTIFICATE_REASON_PRESENCE = 'Certificat de Présence'
CERTIFICATE_REASON_FREE = 'Certificat médical'


class CertificateSignatureSpace(Flowable):
    """Réserve une vraie zone blanche à signer à la main sur le certificat imprimé.

    Aucun fac-similé, tampon ou autre procédé n'est injecté par le logiciel :
    la zone reste volontairement vide pour la signature manuscrite du praticien.
    """

    def __init__(self, font_name: str, text_color=NAVY_BLUE, height=2.4 * cm, line_width=4.8 * cm, signer_name: str = ''):
        super().__init__()
        self.font_name = font_name
        self.text_color = text_color
        self.signature_height = height
        self.line_width = line_width
        self.signer_name = str(signer_name or '').strip()

    def _signature_caption(self) -> str:
        if self.signer_name:
            return f"Dr {self.signer_name} — {SIGNATURE_LABEL}"
        return SIGNATURE_LABEL

    def wrap(self, availWidth, availHeight):
        self.width = availWidth
        # Wrap the complete signer identity; never truncate or shrink it
        # to fit a fixed-width signature line.
        style = ParagraphStyle(
            "CertificateSignatureCaption", fontName=self.font_name,
            fontSize=8, leading=10, textColor=self.text_color,
            alignment=TA_RIGHT, splitLongWords=True,
        )
        caption = escape(SIGNATURE_LABEL)
        if self.signer_name:
            caption = "Dr " + escape(self.signer_name) + "<br/>" + caption
        self._caption = Paragraph(caption, style)
        _, self._caption_height = self._caption.wrap(availWidth, availHeight)
        self.height = self.signature_height + self._caption_height
        return availWidth, self.height

    def draw(self):
        canvas = self.canv
        canvas.saveState()
        effective_line_width = min(self.line_width, self.width * 0.55)
        line_start = self.width - effective_line_width
        line_y = self._caption_height + 0.35 * cm

        canvas.setStrokeColor(self.text_color)
        canvas.setLineWidth(0.5)
        canvas.line(line_start, line_y, self.width, line_y)

        self._caption.drawOn(canvas, 0, 0.10 * cm)
        canvas.restoreState()


class _CertificateConfigView:
    """Vue lecture seule d'une config cabinet avec quelques overrides de rendu."""

    def __init__(self, base, **overrides):
        self._base = base
        self._overrides = overrides

    def __getattr__(self, name):
        if name in self._overrides:
            return self._overrides[name]
        return getattr(self._base, name)


def _append_handwritten_signature_space(elements, font_name: str, text_color, signer_name: str = '') -> None:
    elements.append(Spacer(1, 0.5 * cm))
    elements.append(
        CertificateSignatureSpace(
            font_name=font_name,
            text_color=text_color,
            signer_name=signer_name,
        )
    )


def _days_in_words(n: int) -> str:
    return _DAYS_WORDS.get(n, str(n))


def _certificate_reason_kind(reason: str) -> str:
    """Accepte uniquement les trois types canoniques ; aucun fallback clinique implicite."""
    normalized = str(reason or '').strip().casefold()
    if normalized == CERTIFICATE_REASON_WORK_STOP.casefold():
        return 'work_stop'
    if normalized == CERTIFICATE_REASON_PRESENCE.casefold():
        return 'presence'
    if normalized in {CERTIFICATE_REASON_FREE.casefold(), 'certificat medical'}:
        return 'free'
    raise ValueError('Nature de certificat absente ou non reconnue.')


def _is_free_medical_certificate(reason: str) -> bool:
    try:
        return _certificate_reason_kind(reason) == 'free'
    except ValueError:
        return False


def _safe_filename_component(value, fallback: str = 'PATIENT') -> str:
    """Neutralise séparateurs et caractères de contrôle sans dégrader les accents utiles."""
    text = str(value or '').strip()
    text = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', '_', text)
    text = re.sub(r'\s+', '_', text)
    text = re.sub(r'_+', '_', text).strip(' ._')
    return (text[:80] or fallback)


def _certificate_compression_factors(is_free_medical: bool) -> tuple[float, ...]:
    """Le texte médical libre reste lisible et peut naturellement passer sur plusieurs pages."""
    if is_free_medical:
        return (1.0,)
    return (1.0, 0.9, 0.8, 0.7)


def _safe_pdf_text(value) -> str:
    """Échappe toute donnée variable avant insertion dans un Paragraph ReportLab."""
    return escape(str(value or ''))


def _build_presence_certificate_text(dr_name_pdf: str, honorific: str, patient_name_pdf: str, issue_date: date) -> str:
    """Formulation minimale : aucune nature de soin ou modalité de remise n'est inventée."""
    return (
        f"Je soussigné Dr <b>{dr_name_pdf}</b>, chirurgien-dentiste, certifie avoir constaté la présence de "
        f"{honorific} <b>{patient_name_pdf}</b> à notre cabinet le "
        f"<b>{issue_date.strftime('%d/%m/%Y')}</b>.<br/><br/>"
    )


def _certificate_closing_text() -> str:
    return "Ce certificat est établi pour servir et valoir ce que de droit."


def _format_free_certificate_content(content: str) -> str:
    cleaned = (content or '').strip()
    if not cleaned:
        raise ValueError('Le contenu du certificat médical est requis.')
    return '<br/>'.join(escape(line) for line in cleaned.splitlines())


def _coerce_certificate_date(value, fallback: date) -> date:
    if not value:
        return fallback
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return datetime.strptime(value, '%Y-%m-%d').date()
        except ValueError:
            return fallback
    return fallback


def _resolve_certificate_dates(data, today: date | None = None) -> tuple[date, date]:
    today = today or date.today()
    issue_date = _coerce_certificate_date(getattr(data, 'doc_date', None), today)
    rest_start_date = _coerce_certificate_date(getattr(data, 'start_date', None), issue_date)
    return issue_date, rest_start_date


def _certificate_config_owner_id(user, fallback_user_id: int) -> int:
    """Le branding appartient au cabinet employeur, pas forcément au dentiste connecté."""
    if user is None:
        return fallback_user_id
    getter = getattr(user, 'get_employer_id', None)
    if callable(getter):
        return getter()
    return getattr(user, 'employer_id', None) or getattr(user, 'id', fallback_user_id)


def _certificate_render_config(config):
    """N'imprime jamais un QR VALIDATION tant qu'aucun contrat de vérification réel n'existe.

    Les autres QR configurés par le cabinet (contact, site, localisation...) restent inchangés.
    """
    if not config:
        return config
    qr_enabled = bool(getattr(config, 'qr_code_enabled', False))
    qr_type = str(getattr(config, 'qr_code_type', '') or '').strip().upper()
    if qr_enabled and qr_type == 'VALIDATION':
        return _CertificateConfigView(config, qr_code_enabled=False)
    return config


class CertificatGenerator:
    def __init__(self, output_dir="static/documents"):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)
        self.base_template = BaseTemplate()
        self.styles = getSampleStyleSheet()

    def _calculate_age(self, born, reference_date: date | None = None):
        if not born:
            return 0
        ref_date = reference_date or date.today()
        birth = born.date() if hasattr(born, 'date') else born
        return ref_date.year - birth.year - ((ref_date.month, ref_date.day) < (birth.month, birth.day))

    def _get_save_path(self, patient, data):
        now = datetime.now()
        date_str = now.strftime('%Y%m%d_%H%M%S')
        save_dir = os.path.join(self.output_dir, now.strftime('%Y'), now.strftime('%m'))
        os.makedirs(save_dir, exist_ok=True)
        patient_name = _safe_filename_component(getattr(patient, 'nom', ''), 'PATIENT')
        patient_first_name = _safe_filename_component(getattr(patient, 'prenom', ''), 'SANS_PRENOM')
        safe_name = f"{patient_name.upper()}_{patient_first_name}"
        filename = f"CERTIFICAT_{safe_name}_{date_str}.pdf"
        return os.path.join(save_dir, filename)

    def _draw_canvas(self, canvas, doc, config=None, user=None):
        """Rendu Elite avec signature et QR sûrs."""
        render_config = _certificate_render_config(config)
        self.base_template.draw_static_elements(canvas, doc, config=render_config, draw_legal_ids=False, user=user)

    def _create_header(self, patient, data, p_color, config=None):
        doc_date, _ = _resolve_certificate_dates(data)
        current_date = doc_date.strftime('%d/%m/%Y')
        age = self._calculate_age(patient.date_naissance, doc_date)

        # Date de naissance formatée pour identification obligatoire
        dob_str = ""
        if patient.date_naissance:
            dob = patient.date_naissance.date() if hasattr(patient.date_naissance, 'date') else patient.date_naissance
            dob_str = dob.strftime('%d/%m/%Y')

        font_name = self.base_template.premium_font
        font_bold = self.base_template.premium_bold

        patient_style = ParagraphStyle(
            name='PatientInfo',
            parent=self.styles['Normal'],
            fontName=font_bold,
            fontSize=11,
            textColor=p_color,
            leading=16,
        )
        style_right = ParagraphStyle(
            'DocDate',
            parent=self.styles['Normal'],
            alignment=TA_RIGHT,
            textColor=p_color,
            fontName=font_name,
            fontSize=11,
        )

        patient_display = f"{_safe_pdf_text(patient.nom.upper())} {_safe_pdf_text(patient.prenom.capitalize())}"
        patient_line = f"<b>{patient_display}</b>"
        patient_line += f", {join_unbreakable(age, 'ans')}"

        patient_w = 7.5 * cm
        adaptive_patient_style = self.base_template.get_adaptive_style(patient_style, patient_line, patient_w - 0.2*cm)

        header_content = [[
            Paragraph(patient_line, adaptive_patient_style),
            Paragraph(f"Le : <u>{current_date}</u>", style_right),
        ]]

        header_table = Table(header_content, colWidths=[7.5 * cm, 4.3 * cm])
        header_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
        ]))
        return header_table

    def generate(self, patient, data, db=None, user_id=None):
        filepath = self._get_save_path(patient, data)

        config = None
        user_obj = None
        if db and user_id:
            from backend.models import CabinetConfig, User
            user_obj = db.query(User).filter(User.id == user_id).first()
            config_owner_id = _certificate_config_owner_id(user_obj, user_id)
            config = db.query(CabinetConfig).filter(CabinetConfig.owner_id == config_owner_id).first()

        self.base_template.update_active_fonts(config)
        p_color = colors.HexColor(config.primary_color) if config else NAVY_BLUE
        font_main = self.base_template.premium_font
        font_bold = self.base_template.premium_bold
        issue_date_obj, rest_start_date_obj = _resolve_certificate_dates(data)

        title_style = ParagraphStyle(
            name='TitleA5',
            parent=self.styles['Normal'],
            fontName=font_bold,
            fontSize=18,
            textColor=p_color,
            alignment=TA_CENTER,
            spaceAfter=20,
            leading=22
        )

        elements = [
            Spacer(1, 0.4 * cm),
            Paragraph("<u><b>CERTIFICAT MEDICAL</b></u>", title_style),
            Spacer(1, 1.0 * cm),
            self._create_header(patient, data, p_color, config),
            Spacer(1, 1.8 * cm),
        ]

        age = self._calculate_age(patient.date_naissance, issue_date_obj)
        is_minor = age < 16
        gender = getattr(patient, 'sexe', getattr(patient, 'genre', 'M'))
        is_male = gender in ["Homme", "Garçon", "M", "m", "Male", "male"]

        # L'âge ne détermine jamais la nature du certificat : le praticien a choisi le type.
        hon = "l'enfant" if is_minor else ("Monsieur" if is_male else "Madame")
        eviction_term = "un arrêt de travail"

        reason = str(getattr(data, 'reason', '') or '').strip()
        reason_kind = _certificate_reason_kind(reason)
        days = getattr(data, 'days', 0)
        free_content = getattr(data, 'content', None)
        observations = str(getattr(data, 'observations', '') or '').strip()
        is_free_medical = reason_kind == 'free'
        dr_name = resolve_certificate_signer_name(user_obj)

        # Nettoyage pour éviter "Dr Dr."
        dr_name_clean = dr_name.replace("Dr.", "").replace("Dr ", "").replace("Docteur ", "").strip()
        dr_name_pdf = _safe_pdf_text(dr_name_clean)

        nom_complet = f"{_safe_pdf_text(patient.nom.upper())} {_safe_pdf_text(patient.prenom.capitalize())}"

        certif_text = ""

        if reason_kind == 'work_stop':
            from datetime import timedelta

            days_int = int(days or 0)
            if days_int < 1:
                raise ValueError("La durée de l'arrêt de travail doit être supérieure ou égale à 1 jour.")
            days_label = f"({days_int} jours)"
            end_date = rest_start_date_obj + timedelta(days=days_int - 1)
            date_phrase = (
                f"du <b>{rest_start_date_obj.strftime('%d/%m/%Y')}</b> "
                f"au <b>{end_date.strftime('%d/%m/%Y')} inclus</b>"
            )
            age_text = f", âgé(e) de {join_unbreakable(age, 'ans')}"
            certif_text = (
                f"Je soussigné Dr <b>{dr_name_pdf}</b>, chirurgien-dentiste, certifie que l'état de santé de "
                f"{hon} <b>{nom_complet}</b>{age_text}, nécessite <b>{eviction_term}</b> "
                f"{date_phrase} {days_label}.<br/><br/>"
            )
        elif reason_kind == 'presence':
            certif_text = _build_presence_certificate_text(
                dr_name_pdf,
                hon,
                nom_complet,
                issue_date_obj,
            )
        else:
            certif_text = _format_free_certificate_content(free_content)

        body_style = ParagraphStyle(
            name='CertifBody',
            parent=self.styles['Normal'],
            fontName=font_main,
            fontSize=11,
            textColor=p_color,
            alignment=TA_JUSTIFY,
            leading=18,
        )

        if observations:
            certif_text += f"<b>Observations :</b> {_safe_pdf_text(observations)}<br/><br/>"

        if not is_free_medical:
            certif_text += _certificate_closing_text()

        elements.append(Paragraph(certif_text, body_style))
        _append_handwritten_signature_space(
            elements,
            font_name=font_bold,
            text_color=p_color,
            signer_name=dr_name_clean,
        )

        m_top = (max(config.margin_top, 4.8) if config and config.margin_top else 4.8) * cm
        m_bottom = (config.margin_bottom if config else 3.2) * cm

        p_width_val = A5[0] if isinstance(A5, tuple) else (14.8*cm if A5 == 'A5' else 21.0*cm)
        m_top, m_bottom, m_left, m_right = self.base_template.get_document_margins(config, p_width_val)
        draw_method = lambda canv, d: self._draw_canvas(canv, d, config=config, user=user_obj)

        # Les certificats standard restent compacts sans devenir illisibles.
        # Le certificat médical libre reste à taille normale et peut s'étendre sur plusieurs pages.
        for compression_factor in _certificate_compression_factors(is_free_medical):
            # ReportLab consumes the story in build(); every attempt needs fresh flowables.
            scaled_elements = self._scale_elements(deepcopy(elements), compression_factor)
            doc = SimpleDocTemplate(
                filepath, pagesize=A5,
                rightMargin=m_right, leftMargin=m_left,
                topMargin=m_top, bottomMargin=m_bottom,
            )
            doc.cloture_text = None
            page_counter = PageCounter()
            doc.build(scaled_elements, onFirstPage=draw_method, onLaterPages=draw_method,
                      canvasmaker=page_counter.make_canvas_class())
            if is_free_medical or page_counter.page_count <= 1:
                break

        return filepath.replace("\\", "/")

    def _scale_elements(self, elements, factor):
        """Retourne une copie des éléments avec les ParagraphStyle redimensionnés."""
        if factor >= 0.99:
            return elements
        from reportlab.platypus import Paragraph as RLParagraph, Spacer as RLSpacer
        from reportlab.lib.styles import ParagraphStyle
        scaled = []
        for el in elements:
            if isinstance(el, RLParagraph):
                style = el.style
                new_style = ParagraphStyle(
                    style.name + '_scaled',
                    parent=style,
                    fontSize=max(style.fontSize * factor, 7),
                    leading=max(style.leading * factor if hasattr(style, 'leading') and style.leading else style.fontSize * factor * 1.2, 8),
                    spaceAfter=style.spaceAfter * factor if hasattr(style, 'spaceAfter') else 0,
                )
                scaled.append(RLParagraph(el.text, new_style))
            elif isinstance(el, RLSpacer):
                scaled.append(RLSpacer(el.width, max(el.height * factor, 2)))
            else:
                scaled.append(el)
        return scaled
