import io
import re
import html
from typing import List
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.colors import HexColor
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_JUSTIFY, TA_CENTER, TA_LEFT
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.pdfgen import canvas

class NumberedCanvas(canvas.Canvas):
    """
    A canvas that enables multi-pass page numbering, footers, 
    header styling, and diagonal legal watermarks.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        # Save page state for the second pass
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_decorations(num_pages)
            super().showPage()
        super().save()

    def draw_page_decorations(self, page_count):
        self.saveState()
        
        # 1. Draw Diagonal Watermark
        # Center of A4 is roughly (297.5, 421) in mm, or (297.5 * 72/25.4, 421 * 72/25.4) -> (297, 420) pt.
        # A4 width = 595.27, height = 841.89
        self.setFont("Times-Bold", 32)
        # Extremely light grey for professional legal appearance
        self.setFillColor(HexColor("#F1F2F4"))
        
        self.saveState()
        self.translate(297, 420)
        self.rotate(45)
        watermark_text = "Drafted by Magic Legal — Review by a lawyer recommended"
        self.drawCentredString(0, 0, watermark_text)
        self.restoreState()
        
        # 2. Draw Header Line (Only on Page 2 and later)
        if self._pageNumber > 1:
            self.setStrokeColor(HexColor("#CCCCCC"))
            self.setLineWidth(0.5)
            # A4 margins: Left 72, Right 523 (595 - 72)
            self.line(72, 770, 523, 770)
            self.setFont("Times-Bold", 8)
            self.setFillColor(HexColor("#777777"))
            self.drawString(72, 775, "LEGAL DOCUMENT DRAFT")
        
        # 3. Draw Footer Disclaimer & Page Number
        self.setStrokeColor(HexColor("#E0E0E0"))
        self.setLineWidth(0.5)
        self.line(72, 55, 523, 55) # Divider above footer
        
        self.setFont("Times-Roman", 7.5)
        self.setFillColor(HexColor("#555555"))
        disclaimer = "Disclaimer: This is an AI-generated draft. Please have it reviewed by a qualified lawyer before use."
        self.drawString(72, 42, disclaimer)
        
        page_num_str = f"Page {self._pageNumber} of {page_count}"
        self.setFont("Times-Bold", 8)
        self.drawRightString(523, 42, page_num_str)
        
        self.restoreState()

def safe_markdown_to_html(text: str) -> str:
    """
    Safely escapes text and parses basic Markdown indicators (*, **, __) into ReportLab HTML tags.
    Also handles lists and spacing.
    """
    # 1. Escape special XML/HTML entities
    text = html.escape(text)
    
    # 2. Unescape specific escaped tags we might want or symbols we need
    # Convert bold: **text** -> <b>text</b>
    text = re.sub(r'\*\*(.*?)\*\*', r'<b>\1</b>', text)
    # Convert italic: *text* -> <i>text</i>
    text = re.sub(r'\*(.*?)\*', r'<i>\1</i>', text)
    # Convert underline: __text__ -> <u>\1</u>
    text = re.sub(r'__(.*?)__', r'<u>\1</u>', text)
    
    # Replace newlines inside paragraphs with breaks
    text = text.replace('\n', '<br/>')
    
    return text

def parse_document_to_story(document_text: str, styles) -> List:
    """
    Parses the generated document text block by block and formats it into ReportLab Flowables.
    """
    story = []
    
    # Normalise carriage returns
    document_text = document_text.replace('\r\n', '\n').replace('\r', '\n')
    
    # Split text into blocks by double newlines
    blocks = re.split(r'\n\s*\n', document_text)
    
    title_assigned = False
    
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        
        # Check if block is a heading (starts with one or more #)
        heading_match = re.match(r'^(#{1,6})\s*(.*)', block)
        
        if heading_match:
            hashes, content = heading_match.groups()
            level = len(hashes)
            cleaned_content = safe_markdown_to_html(content.strip())
            
            if level == 1:
                story.append(Paragraph(cleaned_content, styles['LegalTitle']))
                story.append(Spacer(1, 15))
                title_assigned = True
            elif level == 2:
                story.append(Paragraph(cleaned_content, styles['LegalHeading2']))
                story.append(Spacer(1, 10))
            else:
                story.append(Paragraph(cleaned_content, styles['LegalHeading3']))
                story.append(Spacer(1, 8))
                
        # If it doesn't start with '#', check if it's styled like a header
        elif not title_assigned and (block.isupper() and len(block) < 100):
            # Treat first uppercase short block as Title
            story.append(Paragraph(safe_markdown_to_html(block), styles['LegalTitle']))
            story.append(Spacer(1, 15))
            title_assigned = True
            
        elif len(block) < 80 and (block.startswith("DEED") or block.startswith("RENT AGREEMENT") or block.startswith("NON-DISCLOSURE") or block.startswith("MEMORANDUM") or block.startswith("SERVICE AGREEMENT") or block.startswith("EMPLOYMENT CONTRACT")) and not title_assigned:
            story.append(Paragraph(safe_markdown_to_html(block), styles['LegalTitle']))
            story.append(Spacer(1, 15))
            title_assigned = True
            
        # Check if it looks like a signature block at the end
        elif "SIGNATURE" in block.upper() or "IN WITNESS WHEREOF" in block.upper() or block.startswith("Signed, sealed") or "WITNESSES" in block:
            # Add signature layout
            story.append(Spacer(1, 15))
            story.append(Paragraph(safe_markdown_to_html(block), styles['LegalBody']))
            story.append(Spacer(1, 10))
            
        else:
            # Regular paragraph
            html_text = safe_markdown_to_html(block)
            
            # Simple list item check
            if block.startswith('- ') or block.startswith('* ') or re.match(r'^\d+\.', block):
                story.append(Paragraph(html_text, styles['LegalList']))
            else:
                story.append(Paragraph(html_text, styles['LegalBody']))
            
            # Small spacer after each paragraph
            story.append(Spacer(1, 8))
            
    # Add signature tables if not explicitly structured
    # Let's scan if there are generic signature placeholders
    return story

def generate_pdf_stream(document_text: str) -> io.BytesIO:
    """
    Renders the document text as a styled legal PDF and returns it as an in-memory BytesIO stream.
    """
    pdf_buffer = io.BytesIO()
    
    # Page setup
    # Margins: 1 inch (72pt) all around
    doc = SimpleDocTemplate(
        pdf_buffer,
        pagesize=A4,
        leftMargin=72,
        rightMargin=72,
        topMargin=72,
        bottomMargin=72
    )
    
    # Styles definition
    styles = getSampleStyleSheet()
    
    # Custom Legal styles
    legal_title = ParagraphStyle(
        'LegalTitle',
        parent=styles['Normal'],
        fontName='Times-Bold',
        fontSize=15,
        leading=19,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#1A2B4C"), # Deep navy legal theme
        spaceAfter=15
    )
    
    legal_heading2 = ParagraphStyle(
        'LegalHeading2',
        parent=styles['Normal'],
        fontName='Times-Bold',
        fontSize=12,
        leading=16,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#2C3E50"),
        spaceBefore=12,
        spaceAfter=6
    )
    
    legal_heading3 = ParagraphStyle(
        'LegalHeading3',
        parent=styles['Normal'],
        fontName='Times-Bold',
        fontSize=10,
        leading=14,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#2C3E50"),
        spaceBefore=10,
        spaceAfter=4
    )
    
    legal_body = ParagraphStyle(
        'LegalBody',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=10,
        leading=15, # 1.5 line spacing equivalent for legal documents
        alignment=TA_JUSTIFY,
        textColor=colors.HexColor("#111111"),
        spaceAfter=8
    )
    
    legal_list = ParagraphStyle(
        'LegalList',
        parent=legal_body,
        leftIndent=24,
        firstLineIndent=-12
    )
    
    custom_styles = {
        'LegalTitle': legal_title,
        'LegalHeading2': legal_heading2,
        'LegalHeading3': legal_heading3,
        'LegalBody': legal_body,
        'LegalList': legal_list
    }
    
    story = parse_document_to_story(document_text, custom_styles)
    
    # Build Document using our custom canvas for page numbers, header lines, and watermarks
    doc.build(story, canvasmaker=NumberedCanvas)
    
    pdf_buffer.seek(0)
    return pdf_buffer
