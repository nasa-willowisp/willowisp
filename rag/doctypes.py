"""Classify PSI PDFs into document types from their filenames.

Filename-based and approximate (~±5%), but cheap and good enough to route
retrieval. First matching rule wins, so order matters.
"""
import re

DOC_TYPES = {
    "guide": "data guide / interpretation doc",
    "test_sheet": "per-test data sheet",
    "drawing": "engineering drawing / schematic",
    "requirements": "requirements / design / ops doc",
    "paper": "paper / scientific report",
    "presentation": "presentation / fact sheet",
    "other": "other",
    "profile": "investigation profile (PSI metadata)",
    "data_table": "official PSI experimental table (summary)",
    "test_table": "official PSI experimental table (per test)",
}

_RULES = [
    ("guide", r"data.interpretation|data.file.description|\bdod\b|interpretation.document|image.directory|description.document|crew.interface"),
    ("test_sheet", r"test.?sheets?|test.parame?t?r?e?r?s?.notes|test.point.log|dail;?y|flow.traces|velocity.traces|_summary|drophist|proof.?sheet|contact.?sheet|^\d{3,4}_\d{3,4}\.pdf$|image|stitched|update.log|nomenclature|imageframesizes|resultssummary|prelimsummary|dldanalysis|^dld_|^\d{5}(_mfca_all)?\.pdf$|lineprofile|dualflame|^\dg\d\d-|^flex.?\d+(_\w+)?\.pdf$|dropletdata|radial.intensity|^\d\d.?-?\s?\d+[a-z]\s|completion.summary|^\d+ch4_"),
    ("drawing", r"^(s1\d{3}mf|60\d{3}[me]|67\d{3}[me]|80\d{3}m|62 pre|70-23k|lmm-asy)|schematic|drawing|assembly|assy|diagram|board|thermocouple.placement|sheet.mfd|mfd\d|s1101mf|mfa\d|front-window|control.box|backshell|nonconformance"),
    ("requirements", r"srd|erd\b|requirments|requirement|sord|\brdr\b|_rdr_|\bscr\b|_scr_|sar-\d|eird|isrd|vpred|interface.design|\bicd\b|-mem-|^mem-|acme-doc|cdr|plan|procedure|mgueexprs|mguemsg|crew.training|crew.briefing|operations|calibration|engineering|cssci|strategy|verif|software|safety.data"),
    ("paper", r"^\d{11}(_\d+)?\.pdf$|^\d{6,}\.pdf$|et al|paper|aiaa|ices|final|report|rpt|dissertation|_umd_|taskbook|nnx|utilization|aspects of|cool flames in space|modeling|analysis|simulation|extinction|flames in microgravity|anemometry|^\d{3}-\d{4}-\d-pb|strangebehavior|premixed|oscillatory|demosaicing|electric(al)?.field.effects|us.combustion"),
    ("presentation", r"presentation|fact.?sheet|info.sheet|talk|ps-0|ps_0|asgsr|status|objectives|researchers.?guide|unlocking|decisive.step|impact|benefit|overview|poiwg|science\.pdf$|denver|r.and.d"),
]
_COMPILED = [(t, re.compile(rx)) for t, rx in _RULES]


_CITATION = re.compile(r'^\d{4} - .+"')  # PSI citation titles: 2013 - T Farouk, FL Dryer. "Title..."


def classify(filename: str, title: str = "") -> str:
    """title = PSI citation/subcategory text when known. It only corrects files the filename
    rules would call a test sheet / other (e.g. FLEX papers named like test images)."""
    name = re.sub(r"^PSI-\d+_[A-Za-z ]+?_", "", filename).lower()  # strip "PSI-10_Raw Data_" prefixes
    doc_type = next((t for t, rx in _COMPILED if rx.search(name)), "other")
    if doc_type in ("test_sheet", "other"):
        if _CITATION.search(title):
            return "paper"
        if re.search(r"presentation", title, re.I):
            return "presentation"
    return doc_type
