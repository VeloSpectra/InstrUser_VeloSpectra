# SPDX-License-Identifier: GPL-3.0-only
"""Convert the Markdown user guide, including tables and screenshots, to DOCX."""
import os
import re
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

src = os.path.abspath(sys.argv[1])
base = os.path.dirname(src)
out = os.path.splitext(src)[0] + ".docx"
lines = open(src, encoding="utf-8").read().splitlines()

doc = Document()
chinese = "使用说明书" in src
doc.core_properties.title = os.path.splitext(os.path.basename(src))[0]
doc.core_properties.author = "InstrUser_VeloSpectra contributors"
doc.core_properties.language = "zh-CN" if chinese else "en-US"
sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21), Cm(29.7)
sec.left_margin = sec.right_margin = Cm(2.2)
sec.top_margin = sec.bottom_margin = Cm(2)
FONT = "Microsoft YaHei" if chinese else "Calibri"
footer = sec.footer.paragraphs[0]
footer.alignment = 1
footer.add_run("InstrUser_VeloSpectra  1.4.0     /     ").font.size = Pt(9)
number = OxmlElement("w:fldSimple")
number.set(qn("w:instr"), "PAGE")
footer._p.append(number)
doc.styles["Normal"].paragraph_format.widow_control = True


def set_font(style, size=None, bold=None, color=None):
    style.font.name = FONT
    style.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    if size:
        style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    if color:
        style.font.color.rgb = RGBColor.from_string(color)


set_font(doc.styles["Normal"], 10.5)
for name, size in (("Title", 24), ("Heading 1", 16), ("Heading 2", 13), ("Heading 3", 11.5)):
    set_font(doc.styles[name], size, True, "1F3A5F")
doc.styles["Normal"].paragraph_format.space_after = Pt(4)
doc.styles["Normal"].paragraph_format.line_spacing = 1.25


def inline(p, text):
    """Apply emphasis and code styles."""
    for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
        if not part:
            continue
        if part.startswith("**"):
            r = p.add_run(part[2:-2])
            r.bold = True
        elif part.startswith("`"):
            r = p.add_run(part[1:-1])
            r.font.name = "Consolas"
            r.font.color.rgb = RGBColor(0x8B, 0x1E, 0x3F)
        else:
            p.add_run(part)


def shade(cell, color):
    tcPr = cell._tc.get_or_add_tcPr()
    sh = tcPr.makeelement(qn("w:shd"), {qn("w:val"): "clear", qn("w:color"): "auto", qn("w:fill"): color})
    tcPr.append(sh)


i = 0
while i < len(lines):
    ln = lines[i]
    s = ln.strip()
    if not s or s == "---":
        i += 1
        continue
    if s.startswith("# "):
        doc.add_paragraph(s[2:], style="Title")
    elif s.startswith("### "):
        doc.add_heading(s[4:], level=3)
    elif s.startswith("## "):
        doc.add_heading(s[3:], level=1 if re.match(r"\d+\. ", s[3:]) else 2)
    elif s.startswith("!["):
        m = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", s)
        image = doc.add_picture(os.path.join(base, m.group(2)), width=Cm(12.5 if "curve-test" in s else 16.5))
        image._inline.docPr.set("descr",m.group(1))
        pic = doc.paragraphs[-1]
        pic.alignment = 1
        pic.paragraph_format.keep_with_next = True
        pic.paragraph_format.space_after = Pt(1)
        cap = doc.add_paragraph(m.group(1))
        cap.alignment = 1
        cap.runs[0].font.size = Pt(9)
        cap.runs[0].font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    elif s.startswith("|"):
        rows = []
        while i < len(lines) and lines[i].strip().startswith("|"):
            cells = [c.strip().replace("\x00", "|") for c in lines[i].strip().replace("\\|", "\x00").strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                rows.append(cells)
            i += 1
        t = doc.add_table(rows=len(rows), cols=len(rows[0]))
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        widths = {2: [4.6,11.9],3:[4,6,6.5],4:[3,5.2,3.1,5.2]}.get(len(rows[0]), [16.5/len(rows[0])]*len(rows[0]))
        for col, width in zip(t.columns,widths):
            col.width = Cm(width)
        for r, row in enumerate(rows):
            pr = t.rows[r]._tr.get_or_add_trPr()
            pr.append(OxmlElement("w:cantSplit"))
            if r == 0:
                pr.append(OxmlElement("w:tblHeader"))
            for c, txt in enumerate(row):
                cell = t.cell(r, c)
                cell.width = Cm(widths[c])
                cell.text = ""
                fmt = cell.paragraphs[0].paragraph_format
                fmt.space_before = Pt(2)
                fmt.space_after = Pt(3)
                fmt.line_spacing = 1.05
                fmt.keep_with_next = r == 0
                inline(cell.paragraphs[0], txt)
                if r == 0:
                    shade(cell, "DCE6F0")
                    for run in cell.paragraphs[0].runs:
                        run.bold = True
        doc.add_paragraph()
        continue
    elif s.startswith(">"):
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.6)
        inline(p, s.lstrip("> "))
        for r in p.runs:
            r.font.color.rgb = RGBColor(0x44, 0x55, 0x66)
    elif re.match(r"^\s*[-*] ", ln):
        lvl = (len(ln) - len(ln.lstrip())) // 2
        p = doc.add_paragraph(style="List Bullet 2" if lvl else "List Bullet")
        inline(p, re.sub(r"^\s*[-*] ", "", ln))
    elif re.match(r"^\s*\d+\. ", ln):
        # Preserve numbering within each instruction group.
        m = re.match(r"^\s*(\d+)\. (.*)", ln)
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.75)
        p.paragraph_format.first_line_indent = Cm(-0.5)
        inline(p, f"{m.group(1)}. {m.group(2)}")
    else:
        p = doc.add_paragraph()
        inline(p, s)
        if s.startswith("**") and s.endswith("**"):
            p.paragraph_format.keep_with_next = True
    i += 1

doc.save(out)
print("Created", out)
