from ..legacy import LegacyNode


class WordNode(LegacyNode):
    type = "doc_word"
    profile = "word"
    category = "action"


class PdfNode(LegacyNode):
    type = "doc_pdf"
    profile = "pdf"
    category = "action"


class ExcelNode(LegacyNode):
    type = "doc_excel"
    profile = "excel"
    category = "action"
