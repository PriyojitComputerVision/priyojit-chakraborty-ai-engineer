"""A stand-in resume PDF for tests and CI.

The real resume is not in git (the repository is public). The app gets it from
object storage at startup, and local development uses a copy on disk. Tests and
the offline admin evaluation use this generated sample instead: same structure
(several pages of text, a CERTIFICATIONS section with a publication), no
personal details. The certification names are the public ones the admin golden
dataset expects.

    uv run python -m scripts.sample_resume sample-resume.pdf
"""

import sys
import warnings
from pathlib import Path

# Pillow is left out of the install (pyproject [tool.uv]); this PDF has no
# images, so fpdf2's warning about it on import doesn't apply.
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message="Pillow could not be imported")
    from fpdf import FPDF

NAME = "Priyojit Chakraborty"

CERTIFICATIONS = (
    "Microsoft Certified: Azure AI Apps and Agents Developer Associate",
    "OpenAI Technical Practitioner",
    "OpenAI Consultative Solutions Practitioner",
    "Certified Partner Specialist - Gemini Enterprise Agent Development",
    "Certified Partner Specialist - Gemini Enterprise Deployment",
    "Claude Certified Architect - Foundations",
    "Google Generative AI Certification",
    "Microsoft Azure Fundamentals (AZ-900)",
    "Oracle Cloud Infrastructure AI Foundations",
    "Databricks - Generative AI Fundamentals",
    "Springer Conference Publication - NICE-DT 2023",
)

# Enough text per page for several overlapping 2,000-character chunks.
PARAGRAPH = (
    "Sample resume text for automated tests. Built agentic retrieval systems "
    "with hybrid search, guardrails and evaluation, deployed on managed "
    "cloud services with continuous integration. Led small engineering "
    "teams, wrote design documents and reviewed code. This paragraph is "
    "filler that gives the chunker realistic amounts of text to split, with "
    "no personal details of any kind. "
)


def write_sample_resume(path: Path) -> Path:
    pdf = FPDF()
    pdf.set_title(f"{NAME} - Sample Resume")
    pdf.set_author(NAME)
    pdf.set_subject("Resume")
    pdf.set_creator("scripts.sample_resume")
    pdf.set_auto_page_break(auto=True, margin=15)

    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, NAME, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=10)
    pdf.cell(
        0, 6, "Senior AI Engineer (sample)", new_x="LMARGIN", new_y="NEXT"
    )
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "EXPERIENCE", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=10)
    for _ in range(4):
        pdf.multi_cell(0, 5, PARAGRAPH * 4)
        pdf.ln(2)

    pdf.add_page()
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(
        0, 8, "PUBLICATIONS & CERTIFICATIONS", new_x="LMARGIN", new_y="NEXT"
    )
    pdf.set_font("Helvetica", size=10)
    for item in CERTIFICATIONS:
        pdf.cell(0, 6, f"- {item}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "EDUCATION", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=10)
    pdf.multi_cell(0, 5, PARAGRAPH * 2)

    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))
    return path


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "sample-resume.pdf")
    print(write_sample_resume(target))
