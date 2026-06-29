"""Full report stub."""
from fastapi import HTTPException
def build_full_report(work, tree):
    raise HTTPException(status_code=501, detail="PDF export tidak aktif dalam versi demo ini")
def build_parlimen(work, tree, kods, front=False):
    raise HTTPException(status_code=501, detail="PDF export tidak aktif dalam versi demo ini")
