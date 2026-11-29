"""Print the text layer of PDF pages (1-based PDF page numbers). Usage: python pagetext.py DOC_ID 181 [183]"""
import sys
from pathlib import Path
import pymupdf
root = Path(__file__).resolve().parents[2]
doc = pymupdf.open(root / "data" / "raw" / f"{sys.argv[1]}.pdf")
a = int(sys.argv[2]); b = int(sys.argv[3]) if len(sys.argv) > 3 else a
for p in range(a, b + 1):
    print(f"===== {sys.argv[1]} PDF p{p} =====")
    print(doc[p - 1].get_text())
