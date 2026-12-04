import os
from typing import List


def generate_fabrication_pdf_report(
    output_pdf_path: str,
    sheet_index: int,
    sheet_width: float,
    sheet_height: float,
    material: str,
    thickness: float,
    utilization_pct: float,
    spacing: float,
    margin: float,
    packed_results: list,
) -> str:
    """Generate a PDF report with dynamic XRef offsets.

    The PDF objects are built as separate strings and their byte offsets are
    calculated at runtime, eliminating the fragile hard‑coded table.
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_pdf_path)), exist_ok=True)

    # Header and version line
    header = "%PDF-1.4\n%âãÏÓ\n"

    # Object 1 – Catalog
    obj1 = (
        "1 0 obj\n"
        "<< /Type /Catalog /Pages 2 0 R >>\n"
        "endobj\n"
    )
    # Object 2 – Pages
    obj2 = (
        "2 0 obj\n"
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>\n"
        "endobj\n"
    )
    # Object 3 – Page description
    obj3 = (
        "3 0 obj\n"
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\n"
        "endobj\n"
    )
    # Object 5 – Font definition (required before content)
    obj5 = (
        "5 0 obj\n"
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\n"
        "endobj\n"
    )

    # Build the content stream (object 4)
    text_lines = [
        "BT",
        "/F1 18 Tf",
        "50 800 Td",
        f"(CADANEST PRODUCTION FABRICATION REPORT - SHEET #{sheet_index}) Tj",
        "0 -25 Td",
        "/F1 12 Tf",
        f"(Material: {material}  |  Thickness: {thickness:.1f} mm) Tj",
        "0 -18 Td",
        f"(Sheet Stock Dimensions: {sheet_width:.1f} mm x {sheet_height:.1f} mm) Tj",
        "0 -18 Td",
        f"(Border Margin: {margin:.1f} mm  |  Part-to-Part Spacing: {spacing:.1f} mm) Tj",
        "0 -18 Td",
        f"(Sheet Packing Utilization: {utilization_pct:.1f}%) Tj",
        "0 -18 Td",
        f"(Nested Blanks Count: {len(packed_results)}) Tj",
        "0 -30 Td",
        "/F1 14 Tf",
        "(PRODUCTION PARTS CUT LIST:) Tj",
        "0 -20 Td",
        "/F1 10 Tf",
    ]

    for idx, item in enumerate(packed_results[:25]):
        name = item.get("name", f"Part {idx+1}")
        dx = item.get("dx", 0.0)
        dy = item.get("dy", 0.0)
        rot = item.get("rotation", 0.0)
        text_lines.append(f"({idx+1}. {name} - Position: X={dx:.1f}mm, Y={dy:.1f}mm, Rot={rot:.1f}deg) Tj")
        text_lines.append("0 -15 Td")

    if len(packed_results) > 25:
        text_lines.append(f"(... and {len(packed_results) - 25} more nested parts) Tj")
        text_lines.append("0 -15 Td")

    text_lines.append("ET")
    content_stream = "\n".join(text_lines)
    stream_len = len(content_stream.encode("latin1", errors="ignore"))
    obj4 = (
        f"4 0 obj\n"
        f"<< /Length {stream_len} >>\n"
        "stream\n"
        f"{content_stream}\n"
        "endstream\n"
        "endobj\n"
    )

    # Concatenate objects in order to calculate offsets
    parts: List[bytes] = [header.encode('latin1'),
                           obj1.encode('latin1'),
                           obj2.encode('latin1'),
                           obj3.encode('latin1'),
                           obj5.encode('latin1'),
                           obj4.encode('latin1')]
    offsets = []
    current = 0
    for part in parts:
        offsets.append(current)
        current += len(part)
    # Build XRef table dynamically
    xref_entries = ["0000000000 65535 f "]
    for off in offsets[1:]:
        xref_entries.append(f"{off:010d} 00000 n ")
    xref = "xref\n0 {len(xref_entries)}\n" + "\n".join(xref_entries) + "\n"
    trailer = f"trailer\n<< /Size {len(xref_entries)} /Root 1 0 R >>\n"
    startxref = f"startxref\n{current}\n%%EOF\n"
    full_pdf = b"".join(parts) + xref.encode('latin1') + trailer.encode('latin1') + startxref.encode('latin1')
    with open(output_pdf_path, "wb") as f:
        f.write(full_pdf)
    return output_pdf_path
