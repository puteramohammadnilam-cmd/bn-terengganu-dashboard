"""DUN report stub."""
from fastapi import HTTPException
def build_dun_pdf(work, tree, kods):
    raise HTTPException(status_code=501, detail="PDF export tidak aktif dalam versi demo ini")
def build_dun_with_front(work, tree, kods):
    raise HTTPException(status_code=501, detail="PDF export tidak aktif dalam versi demo ini")
