"""Made-up tax PDFs in the layouts Chavanni reads. Every name, number and amount is invented."""

from __future__ import annotations

from collections.abc import Sequence

Cell = tuple[float, str]  # The left edge, or the right edge for an amount (see `right`).
Row = Sequence[Cell | tuple[str, float, str]]

# Helvetica's own, for digits (0.556) and the capitals in the headings that end at an edge.
_WIDTHS = {
    ",": 0.278,
    ".": 0.278,
    "-": 0.333,
    " ": 0.278,
    "I": 0.278,
    "T": 0.611,
    "D": 0.722,
    "U": 0.722,
    "C": 0.722,
    "O": 0.778,
    "S": 0.667,
    "E": 0.667,
    "P": 0.667,
}
SIZE = 8.0


def right(edge: float, text: str) -> tuple[str, float, str]:
    """Text that ends at `edge`, as amounts do."""
    return ("right", edge, text)


def pdf(pages: Sequence[Sequence[Row]]) -> bytes:
    """A plain PDF with one line of text per row, in Helvetica."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids = []
    for rows in pages:
        parts = []
        for i, row in enumerate(rows):
            for cell in row:
                if len(cell) == 3:
                    text = str(cell[2])
                    x = float(cell[1]) - SIZE * sum(_WIDTHS.get(c, 0.556) for c in text)
                else:
                    x, text = float(cell[0]), str(cell[1])
                safe = text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
                parts.append(f"BT /F1 {SIZE} Tf {x:.2f} {800 - i * 14} Td ({safe}) Tj ET")
        stream = "\n".join(parts).encode("latin-1")
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1000 842] /Contents %d 0 R "
            b"/Resources << /Font << /F1 3 0 R >> >> >>" % len(objects)
        )
        kids.append(b"%d 0 R" % len(objects))
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(kids), len(kids))
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (
        len(objects) + 1,
        table,
    )
    return bytes(out)


def computation(
    pan: str,
    name: str,
    *,
    year: str = "2025-2026",
    dividend: int = 500,
    gross: int | None = None,
    refund: int = 6000,
    header: Sequence[Row] = (),
    printed: str = "20.07.2025",
    stt_gain: int = 1000,
    provisions: str = " [As per Normal Provisions]",
) -> bytes:
    """Salary of 10,50,000, two kinds of interest, dividends and a short-term gain; old regime."""
    other = 9000 + 21000 + dividend
    adds_to = 1000000 + stt_gain + other
    gross = adds_to if gross is None else gross
    total = gross - 159000
    tax = 80000
    top: list[Row] = [
        [(48, "Name of Assessee"), (188, name)],
        [(48, "Status"), (188, "Individual"), (373, "Assessment Year"), (508, year)],
        [(48, "PAN"), (188, pan)],
        *header,
        [(48, f"Computation of Total Income{provisions}")],
        [(48, "Income from Salary (Chapter IV A)"), right(578, "10,00,000")],
        [(60, "SAMPLE EMPLOYER LIMITED")],
        [(70, "Salary"), right(408, "11,00,000")],
        [(70, "Less:")],
        [(80, "HRA Exempt"), right(323, "50,000")],
        [right(408, "50,000")],
        [right(492, "10,50,000")],
        [(60, "Gross Salary"), right(492, "10,50,000")],
        [(60, "Less: Standard Deduction u/s 16(ia)"), right(492, "50,000")],
        [right(492, "10,00,000")],
        [(48, "Income from Capital Gain (Chapter IV E)"), right(578, f"{stt_gain}")],
        [(60, "Short Term Capital Gain")],
        [(60, "Capital Gain as per Details Attached (stt)"), right(492, f"{stt_gain}")],
        [(48, "Income from Other Sources (Chapter IV F)"), right(578, f"{other}")],
        [(60, "Interest From Saving Bank A/c(as per Annexure)"), right(492, "9,000")],
        [(60, "Interest on F.D.R.(as per Annexure)"), right(492, "21,000")],
        [(60, "Dividend From Shares"), right(492, f"{dividend}")],
        [right(492, f"{other}")],
        [(48, "Page 1")],
    ]
    rest: list[Row] = [
        [(48, f"NAME OF ASSESSEE : {name} A.Y. {year}")],
        [(48, "Gross Total Income"), right(577, f"{gross}")],
        [(48, "Less: Deductions (Chapter VI-A)")],
        [(48, "u/s 80C")],
        [(60, "P.P.F."), right(407, "1,60,000")],
        [right(492, "1,50,000")],
        [(48, "u/s 80TTA (Interest From Saving Bank Account.)"), right(492, "9,000")],
        [right(577, "1,59,000")],
        [(48, "Total Income"), right(577, f"{total}")],
        [(48, "Round off u/s 288 A"), right(577, f"{round(total, -1)}")],
        [(48, "Income Exempt u/s 10"), right(577, "50,000")],
        [(48, "Tax Due"), right(468, f"{tax - 150}")],
        [(48, "Short Term Capital Gain @ 15%"), right(468, "150")],
        [(48, "Total Tax"), right(468, f"{tax}")],
        [(48, "Health & Education Cess (HEC) @ 4.00%"), right(468, "3,200")],
        [right(468, f"{tax + 3200}")],
        [(48, "T.D.S./T.C.S"), right(468, f"{tax + 3200 + refund}")],
        [right(468, f"-{refund}")],
        [(48, "Refundable (Round off u/s 288B)"), right(468, f"{refund}")],
        [(300, "T.D.S./ T.C.S. From")],
        [(48, "Salary(as per Annexure)"), right(288, f"{tax + 3200 + refund}")],
        [(48, "Due Date for filing of Return July 31, 2025")],
        [(48, "Statement of Short Term Capital Gain (Transaction Tax)")],
        [
            (48, "Sample Flexi Cap Fund"),
            (120, "05/06/2024"),
            right(270, "10000"),
            right(558, "1000"),
        ],
        [
            (48, "TOTAL"),
            right(270, "10000"),
            right(362, "10000"),
            right(463, "9000"),
            right(558, "1000"),
        ],
        [(48, f"Date-{printed}")],
    ]
    return pdf([top, rest])


def filed(number: str, day: str) -> Row:
    return [(48, "Return Filed On"), (188, day), (293, "Acknowledgement No.:"), (458, number)]


def replaces(number: str, day: str) -> Row:
    return [(48, "Original Return"), (188, day), (293, "Acknowledgement No:"), (458, number)]


def year_before(number: str, day: str) -> Row:
    return [
        (48, "Last Year Return Filed On"),
        (188, day),
        (293, "Acknowledgement No.:"),
        (458, number),
    ]


def acknowledgment(
    pan: str,
    name: str,
    *,
    year: str = "2025-26",
    income: str = "8,72,500",
    refund: str = "6,000",
    verifier: str | None = None,
    number: str = "100000000200725",
) -> bytes:
    """Prints its headings sideways, one letter a line, as the newer layout does."""
    tax, paid = 83200, 83200 + int(refund.replace(",", ""))
    return pdf(
        [
            [
                [(28, f"Acknowledgement Number:{number}"), (424, "Date of filing : 20-Jul-2025")],
                [(102, "INDIAN INCOME TAX RETURN ACKNOWLEDGEMENT"), (495, "Assessment")],
                [(504, year)],
                [(36, "PAN"), (125, pan)],
                [(36, "Name"), (125, name)],
                [(36, "Address"), (125, "1, Sample Street")],
                [(36, "Status"), (125, "Individual"), (304, "Form Number"), (484, "ITR-2")],
                [(36, "Filed u/s"), (125, "139(1)-On or before due date")],
                [(70, "Total Income"), (436, "1A"), right(559, income)],
                [(41, "s")],
                [(41, "e"), (70, "Net tax payable"), (436, "4"), right(559, f"{tax}")],
                [(70, "Interest and Fee Payable"), (436, "5"), right(559, "0")],
                [(70, "Total tax, interest and Fee payable"), (436, "6"), right(559, f"{tax}")],
                [(70, "Taxes Paid"), (436, "7"), right(559, f"{paid}")],
                [
                    (70, "(+) Tax Payable /(-) Refundable (6-7)"),
                    (436, "8"),
                    (520, "(-)"),
                    right(559, refund),
                ],
                [
                    (45, "verified by"),
                    (154, "SOMEONE"),
                    (273, "having PAN"),
                    (345, verifier or pan),
                ],
            ]
        ]
    )


def _department(title: str, name: str, pan: str) -> list[Row]:
    return [
        [(10, title), (475, "Financial Year"), (545, "2024-25")],
        [(460, "Assessment Year"), (545, "2025-26")],
        [
            (10, "Permanent Account Number (PAN)"),
            (200, "Aadhaar Number"),
            (390, "Name of Assessee"),
        ],
        [(10, pan), (200, "NA"), (390, name)],
    ]


def tis(pan: str, name: str, *, dividend: str = "500", rent: str | None = None) -> bytes:
    categories = [
        ("Salary", "11,00,000", "SAMPLE EMPLOYER LIMITED"),
        ("Interest from savings bank", "9,000", "SAMPLE BANK LIMITED"),
        ("Interest from deposit", "21,000", "SAMPLE BANK LIMITED"),
        ("Dividend", dividend, "SAMPLE COMPANY LIMITED"),
    ]
    if rent:
        categories.append(("Rent received", rent, "SAMPLE TENANT"))
    first = _department("Taxpayer Information Summary (TIS)", name, pan)
    second: list[Row] = [[(15, "--- Annexure to Taxpayer Information Summary (TIS) ---")]]
    for i, (category, amount, source) in enumerate(categories, start=1):
        row: Row = [(15, f"{i}"), (54, category), right(491, amount), right(580, amount)]
        first.append(row)
        second += [
            row,
            [
                (15, "1"),
                (54, "SFT"),
                (90, "Reported"),
                (190, source),
                (330, "Amount"),
                right(410, amount),
                right(478, amount),
                right(580, amount),
            ],
            [(190, "(ABCDE1234F.AB123)")],
            # A repeat of the same income, which the department doesn't count.
            [
                (15, "2"),
                (54, "TDS"),
                (90, "Repeat"),
                (190, source),
                (330, "Amount"),
                right(410, amount),
                (470, "-"),
                (575, "-"),
            ],
        ]
    first.append([(10, "Generation Date : 18/06/2025, 10:00:00")])
    return pdf([first, second])


def ais(pan: str, name: str, *, refund_for: str = "2024-25", interest: str = "21,000") -> bytes:
    heading: Row = [
        (15, "SR. NO."),
        (54, "INFORMATION CODE"),
        (253, "INFORMATION DESCRIPTION"),
        (462, "INFORMATION SOURCE"),
        (795, "COUNT"),
        (901, "AMOUNT"),
    ]
    return pdf(
        [
            [
                *_department("Annual Information Statement (AIS)", name, pan),
                [(10, "Part B1-Information relating to tax deducted or collected at source")],
                [(10, "Interest from deposit")],
                heading,
                [
                    (15, "1"),
                    (54, "TDS-194A"),
                    (253, "Interest received"),
                    (462, "SAMPLE BANK (ABCDE1234F)"),
                    right(821, "1"),
                    right(934, interest),
                ],
                [
                    (15, "SR. NO."),
                    (54, "QUARTER"),
                    (238, "DATE"),
                    (435, "AMOUNT PAID/CREDITED"),
                    right(676, "TDS DEDUCTED"),
                    right(825, "TDS DEPOSITED"),
                    (834, "STATUS"),
                ],
                [
                    (15, "1"),
                    (54, "Q4(Jan-Mar)"),
                    (238, "31/03/2025"),
                    right(527, "21,000"),
                    right(676, "2,100"),
                    right(825, "2,100"),
                    (834, "Active"),
                ],
                [
                    (15, "2"),
                    (54, "Q4(Jan-Mar)"),
                    (238, "31/03/2025"),
                    right(527, "21,000"),
                    right(676, "2,100"),
                    right(825, "2,100"),
                    (834, "Inactive"),
                ],
                [(10, "Part B4-Information relating to demand and refund")],
                [(10, "Refund")],
                [
                    (15, "SR. NO."),
                    (54, "ASSESSMENT YEAR"),
                    (243, "MODE"),
                    (432, "NATURE OF REFUND"),
                    (621, "REFUND AMOUNT"),
                    (810, "DATE OF PAYMENT"),
                ],
                [
                    (15, "1"),
                    (54, refund_for),
                    (243, "ECS"),
                    (432, "Direct credit"),
                    right(686, "6,300"),
                    (810, "20/08/2025"),
                ],
                [(10, "Generation Date : 18/06/2025, 10:00:00")],
            ]
        ]
    )


def form_26as(pan: str, name: str, *, deducted: str = "89200.00") -> bytes:
    return pdf(
        [
            [
                [(235, "Annual Tax Statement"), (488, "Data updated till 18-Jun-2025")],
                [
                    (5, "Permanent Account Number (PAN)"),
                    (150, pan),
                    (350, "Financial Year"),
                    (405, "2024-25"),
                    (463, "Assessment Year"),
                    (526, "2025-26"),
                ],
                [(46, "Name of Assessee"), (137, name)],
                [(10, "PART-I - Details of Tax Deducted at Source")],
                [
                    (25, "1"),
                    (134, "SAMPLE EMPLOYER LIMITED"),
                    (306, "DELS00000A"),
                    right(427, "1100000.00"),
                    right(504, deducted),
                    right(571, deducted),
                ],
                [
                    (25, "1"),
                    (66, "192"),
                    (114, "31-Mar-2025"),
                    (198, "F"),
                    (247, "05-Jun-2025"),
                    (327, "-"),
                    right(427, "1100000.00"),
                    right(504, "89200.00"),
                    right(571, "89200.00"),
                ],
                [(10, "PART-IV -Details of Tax Deducted at Source u/s 194IB")],
                [
                    (27, "1"),
                    (66, "SAMPLE1"),
                    (173, "SAMPLE TENANT"),
                    (300, "FGHIJ5678K"),
                    (368, "31-Mar-2025"),
                    right(496, "240000.00"),
                    right(573, "0.00"),
                ],
            ]
        ]
    )
