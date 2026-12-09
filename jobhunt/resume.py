"""Load the resume as plain text (PDF, TXT or MD)."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Resume:
    path: Path
    text: str

    @property
    def hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def load_resume(path: Path) -> Resume:
    if not path.exists():
        raise FileNotFoundError(f"Resume not found at {path}. Put your resume there or set JOBHUNT_RESUME_PATH.")
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        text = "\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)
    else:
        text = path.read_text(encoding="utf-8")
    text = "\n".join(line.rstrip() for line in text.splitlines() if line.strip())
    if len(text) < 200:
        raise ValueError(f"Extracted only {len(text)} characters from {path}; is it a scanned PDF? Use a .txt/.md copy.")
    return Resume(path=path, text=text)
