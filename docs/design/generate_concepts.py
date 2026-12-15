"""Regenerate design-only SVG compositions. No application dependencies or data."""

from html import escape
from pathlib import Path

OUT = Path(__file__).parent
LIGHT = {
    "page": "#F6F5EF",
    "surface": "#FFFFFF",
    "muted": "#ECEFE7",
    "ink": "#182D25",
    "secondary": "#52645B",
    "brand": "#155848",
    "on": "#FFFFFF",
    "line": "#D7DDD3",
    "control": "#77857B",
    "good": "#155848",
    "goodbg": "#E8F2EB",
    "amber": "#775514",
    "amberbg": "#FFF3D6",
    "danger": "#A12C30",
    "dangerbg": "#FFF0EE",
}
DARK = {
    "page": "#101C16",
    "surface": "#15251E",
    "muted": "#20352A",
    "ink": "#E9EEE8",
    "secondary": "#B5C3B7",
    "brand": "#ACD8BC",
    "on": "#15251E",
    "line": "#3C5144",
    "control": "#8CA393",
    "good": "#B7DDC3",
    "goodbg": "#213D2F",
    "amber": "#F0D28E",
    "amberbg": "#3E321B",
    "danger": "#FFB6AE",
    "dangerbg": "#442528",
}


class Art:
    def __init__(self, width, height, title, dark=False):
        self.w, self.h, self.p = width, height, DARK if dark else LIGHT
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc"><title id="title">{escape(title)}</title><desc id="desc">Checker design concept. Static fictional content, not live results or a government eligibility judgment. Icons use vector geometry.</desc>'
        ]
        self.rect(0, 0, width, height, "page")

    def color(self, v):
        return self.p.get(v, v)

    def rect(self, x, y, w, h, fill="surface", stroke="none", r=0):
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{self.color(fill)}" stroke="{self.color(stroke)}"/>'
        )

    def text(self, x, y, s, size=16, color="ink", weight=400, serif=False):
        family = "Georgia, serif" if serif else "Arial, sans-serif"
        self.parts.append(
            f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" font-weight="{weight}" fill="{self.color(color)}">{escape(s)}</text>'
        )

    def line(self, x, y, w):
        self.rect(x, y, w, 1, "line")

    def path(self, points, color="brand", width=2):
        self.parts.append(
            f'<polyline points="{points}" fill="none" stroke="{self.color(color)}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>'
        )

    def icon(self, x, y, kind="arrow", color="brand"):
        if kind == "arrow":
            self.path(f"{x},{y + 8} {x + 15},{y + 8} {x + 9},{y + 2}", color)
            self.path(f"{x + 15},{y + 8} {x + 9},{y + 14}", color)
        elif kind == "external":
            self.path(f"{x + 2},{y + 12} {x + 14},{y}", color)
            self.path(f"{x + 5},{y} {x + 14},{y} {x + 14},{y + 9}", color)
        elif kind == "plus":
            self.path(f"{x},{y + 7} {x + 14},{y + 7}", color)
            self.path(f"{x + 7},{y} {x + 7},{y + 14}", color)
        elif kind == "down":
            self.path(f"{x},{y + 3} {x + 7},{y + 10} {x + 14},{y + 3}", color)
        elif kind == "up":
            self.path(f"{x},{y + 10} {x + 7},{y + 3} {x + 14},{y + 10}", color)
        elif kind == "check":
            self.path(f"{x},{y + 7} {x + 5},{y + 12} {x + 15},{y + 1}", color)
        elif kind == "info":
            self.parts.append(
                f'<circle cx="{x + 8}" cy="{y + 8}" r="8" fill="none" stroke="{self.color(color)}" stroke-width="1.5"/>'
            )
            self.path(f"{x + 8},{y + 7} {x + 8},{y + 12}", color)
            self.rect(x + 7, y + 3, 2, 2, color, r=1)
        elif kind == "menu":
            self.path(f"{x},{y + 3} {x + 16},{y + 3}", color)
            self.path(f"{x},{y + 11} {x + 16},{y + 11}", color)

    def logo(self, x, y):
        # Open record bracket + offset indexing line: not an approval tick or seal.
        self.rect(x, y, 32, 32, "brand", r=8)
        self.path(f"{x + 22},{y + 8} {x + 10},{y + 8} {x + 10},{y + 24} {x + 22},{y + 24}", "on", 2)
        self.path(f"{x + 18},{y + 13} {x + 25},{y + 13} {x + 25},{y + 19} {x + 18},{y + 19}", "on", 2)
        self.text(x + 44, y + 25, "Checker", 26, weight=700)

    def header(self):
        x = 16 if self.w < 600 else 120
        self.logo(x, 20)
        if self.w < 600:
            self.text(self.w - 88, 42, "Menu", 14)
            self.icon(self.w - 34, 28, "menu")
        else:
            self.text(982, 41, "How it works", 14, "secondary")
            self.text(1138, 41, "About the results", 14, "secondary")
        self.line(x, 72, self.w - 2 * x)

    def button(self, x, y, w, label, primary=True, icon="arrow"):
        self.rect(x, y, w, 48, "brand" if primary else "surface", "brand", 6)
        self.text(x + 16, y + 30, label, 16, "on" if primary else "brand", 700)
        if icon:
            self.icon(x + w - 32, y + 16, icon, "on" if primary else "brand")

    def field(self, x, y, w, label, value="Not specified", select=False, error=False):
        self.text(x, y, label, 16, weight=700)
        self.rect(x, y + 12, w, 48, "surface", "danger" if error else "control", 6)
        self.text(x + 14, y + 42, value, 16, "secondary")
        if select:
            self.icon(x + w - 30, y + 28, "down", "secondary")

    def badge(self, x, y, label, possible=False):
        c = "amber" if possible else "good"
        bg = "amberbg" if possible else "goodbg"
        w = 118 if possible else 154
        self.rect(x, y, w, 30, bg, r=4)
        self.icon(x + 10, y + 7, "info" if possible else "check", c)
        self.text(x + 34, y + 21, label, 14, c, 700)

    def footer(self, y):
        x = 16 if self.w < 600 else 120
        self.line(x, y, self.w - 2 * x)
        self.text(x, y + 32, "Checker · Independent scheme discovery", 14, "secondary")
        self.text(
            x, y + 57, "Confirm current conditions with the official department.", 14, "secondary"
        ) if self.w > 600 else self.text(x, y + 57, "Confirm conditions on official sources.", 14, "secondary")

    def save(self, name):
        (OUT / (name + ".svg")).write_text("".join(self.parts) + "</svg>")


def discovery(mobile=False):
    a = Art(390 if mobile else 1440, 1420 if mobile else 1220, "Checker / Discovery")
    a.header()
    if mobile:
        a.text(16, 116, "CLARITY BEFORE YOU APPLY", 12, "brand", 700)
        for y, s in [(168, "Find support."), (210, "Know what matters.")]:
            a.text(16, y, s, 34, serif=True)
        a.text(16, 252, "Explore schemes. Understand the conditions.", 16, "secondary")
        a.text(16, 278, "Take your next step with better information.", 16, "secondary")
        a.text(16, 318, "Independent guidance. Not an approval service.", 14, "secondary")
        x, y, w = 16, 352, 358
    else:
        a.text(120, 132, "CLARITY BEFORE YOU APPLY", 12, "brand", 700)
        a.text(120, 211, "Find support.", 56, serif=True)
        a.text(120, 274, "Know what matters.", 56, serif=True)
        a.text(120, 320, "Explore schemes. Understand the conditions.", 18, "secondary")
        a.text(120, 348, "Take your next step with better information.", 18, "secondary")
        a.text(120, 392, "Independent guidance. Not an approval service.", 14, "secondary")
        # One editorial process sheet, not a faux dashboard or fabricated metrics.
        a.rect(918, 119, 402, 288, "surface", "line", 10)
        a.text(946, 158, "A clearer path", 22, serif=True)
        for i, (title, body) in enumerate(
            [
                ("Your situation", "Start with the details that matter."),
                ("The conditions", "See matches and unresolved questions."),
                ("The official source", "Confirm requirements before applying."),
            ]
        ):
            yy = 202 + i * 70
            a.text(946, yy, f"0{i + 1}", 12, "brand", 700)
            a.text(980, yy, title, 16, weight=700)
            a.text(980, yy + 24, body, 14, "secondary")
        a.line(120, 443, 1200)
        a.text(120, 496, "Your starting point", 22, serif=True)
        for i, t in enumerate(
            [
                "Five core details help identify",
                "options worth checking.",
                "Optional answers clarify",
                "additional conditions.",
            ]
        ):
            a.text(120, 535 + 25 * i, t, 16, "secondary")
        a.line(120, 669, 248)
        a.text(120, 704, "Keep sensitive identifiers out.", 14, weight=700)
        a.text(120, 731, "No Aadhaar or bank details needed.", 14, "secondary")
        x, y, w = 432, 475, 888
    h = 840 if mobile else 620
    a.rect(x, y, w, h, "surface", "line", 10)
    xx = x + 20 if mobile else x + 32
    ww = w - (40 if mobile else 64)
    a.text(xx, y + 43, "Your details", 22, weight=700)
    a.text(xx, y + 72, "All five core details are required.", 14, "secondary")
    a.rect(xx, y + 96, ww, 56, "muted", r=6)
    a.text(xx + 12, y + 120, "Describe your situation", 16, "brand", 700)
    a.text(xx + 12, y + 141, "Optional · fill from plain text", 14, "secondary")
    a.icon(xx + ww - 28, y + 116, "plus")
    if mobile:
        for i, (label, val, sel) in enumerate(
            [
                ("State or Union Territory", "Select your state", True),
                ("Age in completed years", "For example, 22", False),
                ("Annual household income (INR)", "For example, 2,00,000", False),
                ("Reservation category", "Select your category", True),
                ("Gender", "Select an option", True),
            ]
        ):
            a.field(xx, y + 190 + i * 96, ww, label, val, sel)
        a.line(xx, y + 667, ww)
        a.text(xx, y + 699, "More about you (optional)", 16, weight=700)
        a.icon(xx + ww - 22, y + 685, "plus")
        a.button(xx, y + 732, ww, "Find schemes")
        a.text(xx + 104, y + 815, "Reset details", 14, "brand")
        a.footer(1318)
    else:
        a.field(xx, y + 196, 400, "State or Union Territory", "Select your state", True)
        a.field(xx + 424, y + 196, 400, "Age in completed years", "For example, 22")
        a.field(xx, y + 292, 824, "Annual household income (INR)", "For example, 2,00,000")
        a.text(xx, y + 376, "For a year, not a month. Enter the amount in rupees.", 14, "secondary")
        a.field(xx, y + 421, 400, "Reservation category", "Select your category", True)
        a.field(xx + 424, y + 421, 400, "Gender", "Select an option", True)
        a.line(xx, y + 505, ww)
        a.text(xx, y + 540, "More about you (optional)", 16, weight=700)
        a.icon(xx + ww - 22, y + 526, "plus")
        a.button(xx, y + 560, 190, "Find schemes")
        a.text(xx + 708, y + 590, "Reset details", 14, "brand")
        a.footer(1130)
    a.save("mobile-discovery" if mobile else "desktop-discovery")


def article(a, x, y, w, possible=False, mobile=False):
    a.rect(x, y, w, 378 if mobile else 324, "surface", "line", 10)
    p = 20 if mobile else 24
    xx = x + p
    ww = w - 2 * p
    a.badge(xx, y + 20, "Possible" if possible else "Likely eligible", possible)
    a.text(
        xx,
        y + 80,
        "Skills and training support" if possible else "Learning support programme",
        20 if mobile else 22,
        weight=700,
    )
    a.text(xx, y + 107, "Illustrative scheme · State" if possible else "Illustrative scheme · Central", 14, "secondary")
    a.line(xx, y + 126, ww)
    a.text(
        xx,
        y + 158,
        "Needs checking" if possible else "What matches your details",
        16,
        "amber" if possible else "ink",
        700,
    )
    if possible:
        a.rect(xx, y + 173, ww, 66 if mobile else 48, "amberbg", r=4)
        a.icon(xx + 12, y + 187, "info", "amber")
        a.text(
            xx + 38,
            y + 196,
            "Education information is missing." if mobile else "Sample condition: education information is missing.",
            14,
            "amber",
        )
        if mobile:
            a.text(xx + 12, y + 223, "Confirmation is still needed.", 14, "amber")
    else:
        a.icon(xx, y + 179, "check", "good")
        a.text(xx + 28, y + 193, "Sample: enrollment status matches.", 14, "good")
        a.text(xx, y + 224, "Confirm the full requirements.", 14, "secondary")
    yy = y + (270 if mobile else 251)
    a.text(xx, yy, "Details and requirements", 16, "brand", 700)
    a.icon(xx + ww - 20, yy - 14, "plus")
    a.button(xx, yy + 22, ww if mobile else 224, "Official information", False, "external")
    if not mobile:
        a.text(xx + 246, yy + 51, "Opens the source in a new tab.", 14, "secondary")


def results(mobile=False, dark=False):
    a = Art(390 if mobile else 1440, 1450 if mobile else 1240, "Checker / Results" + (" / Dark" if dark else ""), dark)
    a.header()
    if mobile:
        a.text(16, 115, "YOUR SCHEME OPTIONS", 12, "brand", 700)
        a.text(16, 163, "Clarity for your", 32, serif=True)
        a.text(16, 202, "next step.", 32, serif=True)
        a.text(16, 239, "Neither result category guarantees approval.", 14, "secondary")
        a.badge(16, 261, "Likely eligible")
        a.badge(184, 261, "Possible", True)
        a.line(16, 314, 358)
        a.text(16, 348, "Your details", 16, weight=700)
        a.text(256, 348, "Show / edit", 14, "brand")
        a.icon(352, 334, "down")
        a.line(16, 372, 358)
        a.text(16, 407, "FICTIONAL SAMPLE · NOT LIVE RESULTS", 12, "secondary", 700)
        a.text(16, 453, "Likely eligible · 1", 22, weight=700)
        article(a, 16, 477, 358, mobile=True)
        a.text(16, 910, "Possible · 1", 22, weight=700)
        article(a, 16, 934, 358, True, True)
        a.footer(1360)
    else:
        a.text(120, 131, "YOUR SCHEME OPTIONS", 12, "brand", 700)
        a.text(120, 192, "Clarity for your next step.", 40, serif=True)
        a.text(120, 232, "Understand what matches, what is missing and where to confirm.", 18, "secondary")
        a.badge(120, 261, "Likely eligible")
        a.badge(288, 261, "Possible", True)
        a.text(922, 282, "FICTIONAL SAMPLE · NOT LIVE RESULTS", 12, "secondary", 700)
        a.line(120, 322, 1200)
        a.text(120, 375, "Your details", 22, weight=700)
        a.text(120, 411, "Review or change your details.", 14, "secondary")
        a.text(120, 450, "Show profile", 16, "brand")
        a.icon(345, 435, "down")
        a.line(120, 479, 248)
        a.text(120, 520, "Read the result,", 22, serif=True)
        a.text(120, 550, "not a prediction.", 22, serif=True)
        for i, t in enumerate(
            [
                "Likely eligible: checked",
                "conditions appear to match.",
                "",
                "Possible: more information",
                "or confirmation is needed.",
                "",
                "Neither is an approval.",
            ]
        ):
            a.text(120, 589 + i * 24, t, 14, "secondary")
        a.text(432, 374, "Likely eligible", 24, weight=700)
        a.text(1182, 374, "Showing 1 of 1", 14, "secondary")
        article(a, 432, 397, 888)
        a.text(432, 774, "Possible", 24, weight=700)
        a.text(1182, 774, "Showing 1 of 1", 14, "secondary")
        article(a, 432, 797, 888, True)
        a.footer(1150)
    a.save(("mobile" if mobile else "desktop") + ("-dark" if dark else "-results"))


def expanded():
    a = Art(1440, 1300, "Checker / Expanded optional form")
    a.header()
    a.text(120, 141, "A little more context.", 40, serif=True)
    a.text(120, 182, "Optional answers can help clarify conditions. Not sure is a valid answer.", 18, "secondary")
    a.text(120, 260, "YOUR DETAILS", 12, "brand", 700)
    a.text(120, 300, "Core details completed", 18, weight=700)
    a.text(120, 334, "Review core details", 16, "brand")
    a.icon(345, 321, "down")
    a.text(120, 414, "Keep answers accurate.", 22, serif=True)
    for i, t in enumerate(
        [
            "Only answer what you know.",
            "Leaving a detail unspecified",
            "does not mean No.",
            "No document uploads needed.",
        ]
    ):
        a.text(120, 455 + 26 * i, t, 15, "secondary")
    x = 432
    a.rect(x, 236, 888, 946, "surface", "line", 10)
    a.text(x + 32, 282, "More about you", 24, weight=700)
    a.icon(1255, 263, "up")
    a.text(x + 32, 316, "Optional · fictional sample answers shown", 14, "secondary")
    for y, title in [(363, "Education"), (554, "Household and status"), (839, "Work and residence")]:
        a.text(x + 32, y, title, 18, weight=700)
        a.line(x + 32, y + 16, 824)
    a.field(464, 417, 400, "Currently enrolled?", "Not sure", True)
    a.field(888, 417, 400, "Current or highest education", "Not specified", True)
    for xx, y, label, v in [
        (464, 608, "Below Poverty Line status?", "Not sure"),
        (888, 608, "Minority community status?", "Not sure"),
        (464, 712, "Disability of 40% or more?", "Not sure"),
        (888, 712, "Widow or destitute status?", "Not sure"),
        (464, 893, "Farmer / agricultural worker?", "No"),
        (888, 893, "Area of residence", "Urban"),
    ]:
        a.field(xx, y, 400, label, v, True)
    a.field(464, 991, 400, "Senior citizen status (60+)?", "Not sure", True)
    a.button(464, 1102, 190, "Find schemes")
    a.footer(1210)
    a.save("desktop-expanded-form")


def details():
    a = Art(1440, 1240, "Checker / Expanded scheme details")
    a.header()
    a.text(120, 134, "YOUR SCHEME OPTIONS", 12, "brand", 700)
    a.text(120, 182, "The detail behind the result.", 40, serif=True)
    a.text(120, 234, "FICTIONAL SAMPLE CONTENT · NO LIVE ELIGIBILITY JUDGMENT", 12, "secondary", 700)
    x = 120
    y = 270
    a.rect(x, y, 1200, 850, "surface", "line", 10)
    a.badge(152, 298, "Possible", True)
    a.text(152, 370, "Skills and training support", 30, weight=700)
    a.text(152, 402, "Illustrative scheme · State", 16, "secondary")
    a.text(152, 448, "Details and requirements", 18, "brand", 700)
    a.icon(1256, 431, "up")
    a.line(152, 471, 1136)
    a.text(152, 514, "Overview and benefits", 22, weight=700)
    a.text(152, 551, "This is a layout example. Full source wording belongs here;", 16, "secondary")
    a.text(152, 577, "benefit amounts and qualifications are never invented.", 16, "secondary")
    a.text(152, 634, "What matches your details", 18, weight=700)
    a.icon(152, 655, "check", "good")
    a.text(181, 670, "Sample condition: state information matches.", 16, "good")
    a.rect(152, 706, 696, 118, "amberbg", r=4)
    a.icon(170, 724, "info", "amber")
    a.text(200, 739, "Needs checking", 18, "amber", 700)
    a.text(170, 774, "Sample: qualifying education information is missing.", 16, "amber")
    a.text(170, 801, "Some requirements need confirmation from the department.", 16, "amber")
    a.text(152, 874, "Documents and application process", 22, weight=700)
    a.text(152, 911, "Not listed in this illustrative record.", 16, "secondary")
    a.text(152, 938, "Check the official source before preparing an application.", 16, "secondary")
    a.line(888, 514, 400)
    a.text(888, 551, "SOURCE AND CONTEXT", 12, "secondary", 700)
    a.text(888, 591, "Catalog review date", 16, weight=700)
    a.text(888, 618, "Not available in this example", 14, "secondary")
    a.text(888, 669, "A link is not a verification badge.", 16, weight=700)
    for i, t in enumerate(
        ["Confirm current conditions with", "the responsible department.", "No eligibility percentage is shown."]
    ):
        a.text(888, 702 + i * 25, t, 15, "secondary")
    a.button(888, 811, 370, "Official information", False, "external")
    a.text(888, 890, "Matched facts and ranking relevance", 14, "secondary")
    a.text(888, 916, "are aids, not approval probabilities.", 14, "secondary")
    a.line(152, 988, 1136)
    a.text(152, 1026, "About this result", 16, weight=700)
    a.text(
        152,
        1060,
        "Possible means more information or confirmation is needed. It does not mean approval.",
        16,
        "secondary",
    )
    a.footer(1150)
    a.save("desktop-scheme-details")


def mobile_state(empty=False):
    a = Art(390, 1030 if empty else 1240, "Checker / " + ("Empty results" if empty else "Validation error"))
    a.header()
    if empty:
        a.text(16, 118, "YOUR SCHEME OPTIONS", 12, "brand", 700)
        a.text(16, 174, "No matches yet.", 32, serif=True)
        a.rect(16, 213, 358, 78, "surface", "line", 10)
        a.text(36, 247, "Your details", 18, weight=700)
        a.text(36, 273, "Review before changing any answers.", 14, "secondary")
        # Magnifier is drawn, not a missing Unicode glyph.
        a.parts.append('<circle cx="52" cy="360" r="18" fill="none" stroke="#155848" stroke-width="2"/>')
        a.path("65,373 82,390")
        for i, t in enumerate(["We couldn’t identify matches", "from the information available."]):
            a.text(16, 440 + i * 28, t, 22, serif=True)
        for i, t in enumerate(
            [
                "Check that your details are accurate.",
                "Some scheme conditions may need",
                "confirmation from an official source.",
            ]
        ):
            a.text(16, 535 + i * 26, t, 16, "secondary")
        a.button(16, 650, 358, "Check your details")
        a.text(16, 746, "A useful next step", 18, weight=700)
        for i, t in enumerate(
            [
                "Confirm options with the responsible",
                "department. Do not change true income",
                "or status simply to find a match.",
            ]
        ):
            a.text(16, 783 + i * 25, t, 15, "secondary")
        a.footer(938)
        a.save("mobile-empty-results")
    else:
        a.text(16, 124, "Let’s check those details.", 28, serif=True)
        a.rect(16, 155, 358, 132, "dangerbg", r=6)
        a.icon(32, 176, "info", "danger")
        a.text(60, 191, "Two details need attention", 18, "danger", 700)
        a.text(32, 230, "Enter your age.", 16, "danger")
        a.text(32, 259, "Enter annual household income.", 16, "danger")
        a.rect(16, 316, 358, 802, "surface", "line", 10)
        a.text(36, 358, "Your details", 22, weight=700)
        a.text(36, 386, "Fictional incomplete example", 14, "secondary")
        a.field(36, 432, 318, "State or Union Territory", "Maharashtra", True)
        a.field(36, 535, 318, "Age in completed years", "", error=True)
        a.text(36, 617, "Enter your age in completed years.", 14, "danger")
        a.field(36, 675, 318, "Annual household income (INR)", "", error=True)
        a.text(36, 757, "Enter an annual amount in rupees.", 14, "danger")
        a.field(36, 815, 318, "Reservation category", "General", True)
        a.field(36, 914, 318, "Gender", "Female", True)
        a.button(36, 1020, 318, "Find schemes")
        a.footer(1150)
        a.save("mobile-validation-error")


for mobile in (False, True):
    discovery(mobile)
    results(mobile)
    results(mobile, True)
expanded()
details()
mobile_state()
mobile_state(True)

# Same geometry and content: compare identity, not unrelated page treatments.
a = Art(1440, 650, "Checker / Palette decision")
a.text(72, 74, "One product. Two credible directions.", 36, serif=True)
a.text(72, 112, "Selected: forest green. Navy retained here as a comparison only.", 18, "secondary")
for x, name, fill, text in [
    (72, "Forest / selected", "#155848", "Distinctive, calm, editorial."),
    (756, "Navy / alternative", "#173B63", "Precise, familiar, software-led."),
]:
    a.rect(x, 156, 612, 376, "surface", "line", 10)
    a.rect(x + 24, 182, 40, 40, fill, r=8)
    a.text(x + 80, 210, name, 24, weight=700)
    a.text(x + 24, 274, "Find support.", 40, serif=True)
    a.text(x + 24, 323, "Know what matters.", 40, serif=True)
    a.rect(x + 24, 355, 220, 48, fill, r=6)
    a.text(x + 40, 386, "Find schemes", 16, "#FFFFFF", 700)
    a.icon(x + 212, 371, "arrow", "#FFFFFF")
    a.text(x + 24, 456, text, 18, "secondary")
a.text(
    72,
    590,
    "Green is brand identity. Eligibility still requires an explicit status label and explanation.",
    18,
    "secondary",
)
a.save("palette-comparison")
