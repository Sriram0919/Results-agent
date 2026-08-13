from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree

from .models import ExtractionResult, FinancialMetric


ALIASES = {
    "revenue": ("revenuefromoperations", "revenuefromsaleofproducts", "revenue"),
    "total_income": ("totalincome",),
    "ebitda": ("earningsbeforeinteresttaxdepreciationandamortisation", "ebitda"),
    "pbt": ("profitbeforetax", "profitlossbeforetax"),
    "pat": (
        "profitlossfortheperiod", "profitforperiod", "profitaftertax",
        "profitlossattributabletoownersofparent",
        "profitlossattributabletoownersofcompany",
        "profitattributabletoownersofparent",
    ),
    "eps_basic": ("basicearningslosspershare", "basiceps"),
    "other_income": ("otherincome",),
    "finance_cost": ("financecosts", "financecost"),
    "tax_expense": ("taxexpense", "incometaxexpense"),
    "exceptional_items": ("exceptionalitems", "exceptionalitem"),
    "total_expenses": ("totalexpenses",),
    "depreciation": ("depreciationandamortisationexpense", "depreciationexpense"),
}

CRITICAL = ("revenue", "pat")


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1].lower()


def _decimal(text: str | None) -> Decimal | None:
    if not text:
        return None
    cleaned = re.sub(r"[^0-9().-]", "", text.strip()).replace("(", "-").replace(")", "")
    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


def to_inr_crore(value: Decimal | None, unit: str, scale: int = 0) -> Decimal | None:
    if value is None:
        return None
    scaled = value * (Decimal(10) ** scale)
    normal = unit.lower().replace("₹", "inr").replace("rs.", "inr").strip()
    if "crore" in normal:
        return scaled
    if "lakh" in normal:
        return scaled / Decimal(100)
    if "million" in normal:
        return scaled / Decimal(10)
    if "billion" in normal:
        return scaled * Decimal(100)
    if normal in ("inr", "rupee", "rupees") or normal.endswith(":inr"):
        return scaled / Decimal("10000000")
    return scaled


def _periods(root: ElementTree.Element) -> dict[str, tuple[date, date]]:
    output: dict[str, tuple[date, date]] = {}
    for context in root.iter():
        if _local_name(context.tag) != "context":
            continue
        context_id = context.attrib.get("id", "")
        start = end = instant = ""
        for child in context.iter():
            name = _local_name(child.tag)
            if name == "startdate":
                start = child.text or ""
            elif name == "enddate":
                end = child.text or ""
            elif name == "instant":
                instant = child.text or ""
        try:
            if instant:
                point = date.fromisoformat(instant[:10])
                output[context_id] = (point, point)
            elif start and end:
                output[context_id] = (date.fromisoformat(start[:10]), date.fromisoformat(end[:10]))
        except ValueError:
            continue
    return output


def _unit_map(root: ElementTree.Element) -> dict[str, str]:
    result: dict[str, str] = {}
    for unit in root.iter():
        if _local_name(unit.tag) != "unit":
            continue
        measure = next((x.text or "" for x in unit.iter() if _local_name(x.tag) == "measure"), "")
        result[unit.attrib.get("id", "")] = measure
    return result


def _statement_type(root: ElementTree.Element) -> str:
    words = " ".join((element.text or "") for element in root.iter()).lower()
    if "consolidated" in words:
        return "consolidated"
    if "standalone" in words:
        return "standalone"
    return "unknown"


def parse_xbrl(payload: str) -> ExtractionResult:
    root = ElementTree.fromstring(payload)
    periods = _periods(root)
    units = _unit_map(root)
    facts: dict[str, list[tuple[date, date, Decimal]]] = {name: [] for name in ALIASES}
    for element in root.iter():
        label = _local_name(element.tag)
        metric = next((name for name, aliases in ALIASES.items() if label in aliases), None)
        context = periods.get(element.attrib.get("contextRef", ""))
        value = _decimal(element.text)
        if metric is None or context is None or value is None:
            continue
        scale = int(element.attrib.get("scale", "0") or 0)
        unit = units.get(element.attrib.get("unitRef", ""), element.attrib.get("unitRef", "INR"))
        converted = value if metric == "eps_basic" else to_inr_crore(value, unit, scale)
        facts[metric].append((context[0], context[1], converted))

    all_periods = sorted({end for values in facts.values() for _, end, _ in values}, reverse=True)
    latest = all_periods[0] if all_periods else None
    warnings: list[str] = []
    metrics: list[FinancialMetric] = []
    for name, values in facts.items():
        values.sort(key=lambda row: row[1], reverse=True)
        current = next((value for _, end, value in values if end == latest), None)
        older = [value for _, end, value in values if latest is not None and end < latest]
        metrics.append(FinancialMetric(
            name=name,
            current=current,
            previous_quarter=older[0] if older else None,
            previous_year=older[3] if len(older) >= 4 else (older[-1] if older else None),
            unit="per share" if name == "eps_basic" else "INR crore",
            confidence="high" if current is not None else "low",
        ))
    critical_present = all(next((m.current for m in metrics if m.name == key), None) is not None for key in CRITICAL)
    statement = _statement_type(root)
    if statement == "unknown":
        warnings.append("Could not establish consolidated versus standalone statement")
    if not critical_present:
        warnings.append("Revenue or PAT is missing")
    confidence = "high" if critical_present and statement != "unknown" else "low"
    exceptional = next((m.current for m in metrics if m.name == "exceptional_items"), None)
    return ExtractionResult(
        statement_type=statement,
        reporting_period=latest.isoformat() if latest else "",
        source_type="xbrl",
        metrics=tuple(metrics),
        exceptional_items=exceptional,
        overall_confidence=confidence,
        status="verified" if confidence == "high" else "manual_verification_required",
        warnings=tuple(warnings),
    )


PDF_PATTERNS = {
    "revenue": r"revenue\s+from\s+operations\s+([\d,().-]+)",
    "total_income": r"total\s+income\s+([\d,().-]+)",
    "pbt": r"profit\s+before\s+tax\s+([\d,().-]+)",
    "pat": r"(?:net\s+profit|profit.*?(?:after\s+tax|for\s+the\s+(?:period|year)))\s+([\d,().-]+)",
    "eps_basic": r"basic\s+(?:earnings.*?share|eps)\s+([\d,().-]+)",
    "exceptional_items": r"exceptional\s+items?\s+([\d,().-]+)",
    "tax_expense": r"tax\s+expense\s+([\d,().-]+)",
    "ebitda": r"(?:operating\s+profit|ebitda)\s+([\d,().-]+)",
    "total_expenses": r"total\s+expenses\s+([\d,().-]+)",
    "depreciation": r"depreciation(?:\s+and\s+amortisation)?\s+expense\s+([\d,().-]+)",
}

PDF_ROW_LABELS = {
    "revenue": ("revenue from operations",),
    "total_income": ("total income",),
    "pbt": ("loss before tax", "profit before tax"),
    "pat": (
        "profit/(loss) for the period", "profit / (loss) for the period",
        "profit/(loss) for the year", "profit / (loss) for the year",
        "profit for the period", "loss for the period", "profit for the year",
        "loss for the year", "profit after tax", "net profit", "net loss",
    ),
    "eps_basic": ("basic (in", "basic earnings per share", "basic eps"),
    "exceptional_items": ("exceptional items",),
    "tax_expense": ("tax expense", "total tax expense"),
    "ebitda": ("operating profit", "ebitda"),
    "total_expenses": ("total expenses",),
    "depreciation": ("depreciation and amortisation expense", "depreciation expense"),
}


def _row_numbers(line: str) -> list[Decimal]:
    candidates = re.findall(r"(?<![A-Za-z])(?:\([\d,.]+\)|-?\d[\d,]*(?:\.\d+)?)", line)
    return [value for raw in candidates if (value := _decimal(raw)) is not None]


def _table_cells(line: str) -> list[Decimal | None]:
    tokens = re.findall(r"(?<!\S)(?:\([\d,.]+\)|-?\d[\d,]*(?:\.\d+)?|[-—–])(?=\s|$)", line)
    cells: list[Decimal | None] = []
    for token in tokens[-5:]:
        cells.append(None if token in {"-", "—", "–"} else _decimal(token))
    return cells


def _table_values(text: str, labels: tuple[str, ...]) -> tuple[list[Decimal | None], str, str]:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        lower = " ".join(line.lower().split())
        if any(label in lower for label in labels):
            values = _table_cells(line)
            evidence_line = line.strip()
            if not any(value is not None for value in values):
                for following in lines[index + 1:index + 3]:
                    values = _table_cells(following)
                    if any(value is not None for value in values):
                        evidence_line = f"{line.strip()} | {following.strip()}"
                        break
            if any(value is not None for value in values):
                label = next(label for label in labels if label in lower)
                return values, label, evidence_line
    return [], "", ""


def _looks_corrupted(text: str) -> bool:
    replacement_ratio = text.count("�") / max(len(text), 1)
    critical = sum(label in text.lower() for label in ("revenue from operations", "profit", "earnings per share"))
    suspicious = len(re.findall(r"[©@][\w\d]", text))
    return replacement_ratio > 0.001 or critical < 2 or suspicious >= 2


def _statement_section(text: str) -> tuple[str, str]:
    headings = list(re.finditer(r"(?im)^.*?\b(standalone|consolidated)\b.*?financial\s+results.*$", text))
    if not headings:
        lower = text.lower()
        statement = "consolidated" if "consolidated" in lower else "standalone" if "standalone" in lower else "unknown"
        return text, statement
    chosen = next((item for item in headings if item.group(1).lower() == "consolidated"), headings[0])
    start = chosen.start()
    end = next((item.start() for item in headings if item.start() > start), len(text))
    return text[start:end], chosen.group(1).lower()


def _column_schema(text: str) -> tuple[str, bool]:
    """Describe whether the result-table header proves the usual quarter columns."""
    header = " ".join(text[:12000].lower().split())
    has_current = bool(re.search(r"(?:3|three)\s+months?\s+ended|quarter\s+ended", header))
    has_previous_quarter = "preceding" in header and bool(re.search(r"(?:3|three)\s+months?|quarter", header))
    has_previous_year = "corresponding" in header and ("previous year" in header or "preceding year" in header)
    if has_current and has_previous_quarter and has_previous_year:
        return "current quarter | previous quarter | previous-year quarter", True
    return "positional columns; header not fully established", False


def parse_pdf_text(text: str, source_type: str = "pdf_text") -> ExtractionResult:
    text, statement = _statement_section(text)
    column_basis, header_verified = _column_schema(text)
    normal = " ".join(text.split())
    lower = normal.lower()
    unit = "INR crore"
    if "in lakhs" in lower or "in lakh" in lower:
        unit = "INR lakh"
    elif "in millions" in lower or "in million" in lower:
        unit = "INR million"
    metrics: list[FinancialMetric] = []
    for name, pattern in PDF_PATTERNS.items():
        values, source_label, source_line = _table_values(text, PDF_ROW_LABELS.get(name, ()))
        if not values:
            match = re.search(pattern, lower, re.IGNORECASE)
            values = [_decimal(match.group(1))] if match and _decimal(match.group(1)) is not None else []
            source_label = name if match else ""
            source_line = match.group(0) if match else ""
        converted = [value if value is None or name == "eps_basic" else to_inr_crore(value, unit) for value in values]
        metrics.append(FinancialMetric(
            name=name,
            current=converted[0] if converted else None,
            previous_quarter=converted[1] if len(converted) > 1 else None,
            previous_year=converted[2] if len(converted) > 2 else None,
            unit="per share" if name == "eps_basic" else "INR crore",
            confidence="medium" if converted else "low",
            source_label=source_label,
            source_line=source_line,
            column_basis=column_basis if len(converted) >= 3 else "single-value fallback",
        ))
    critical_present = all(next((m.current for m in metrics if m.name == key), None) is not None for key in CRITICAL)
    warnings = ["PDF extraction requires XBRL or table cross-check"]
    if statement == "unknown":
        warnings.append("Could not establish consolidated versus standalone statement")
    if not header_verified:
        warnings.append("Quarter-column header could not be fully established")
    confidence = "medium" if critical_present and statement != "unknown" else "low"
    if next((m.current for m in metrics if m.name == "pat"), None) is None:
        warnings.append("PAT row or current-period column could not be mapped reliably")
    suspicious = [m.name for m in metrics if m.yoy_percent is not None and abs(m.yoy_percent) >= Decimal("99.5")]
    if suspicious:
        warnings.append("Extreme percentage change requires source-table verification: " + ", ".join(suspicious))
        confidence = "low"
    by_name = {metric.name: metric for metric in metrics}
    pbt, tax, pat = (by_name.get(name) for name in ("pbt", "tax_expense", "pat"))
    pat_validation = "extracted_not_cross_checked"
    if pbt and tax and pat and None not in (pbt.current, tax.current, pat.current):
        difference = abs((pbt.current - tax.current) - pat.current)
        tolerance = max(Decimal("1"), abs(pat.current) * Decimal("0.08"))
        if difference > tolerance:
            warnings.append(f"PAT consistency failed: |PBT - tax - PAT| = {difference} crore")
            confidence = "low"
            pat_validation = "accounting_check_failed"
        else:
            pat_validation = "accounting_check_passed"
    if critical_present and statement != "unknown" and header_verified and pat_validation == "accounting_check_passed" and not suspicious:
        confidence = "high"
    metrics = [replace(
        metric,
        validation=(pat_validation if metric.name == "pat" and metric.current is not None else "extracted" if metric.current is not None else "missing"),
    ) for metric in metrics]
    status = "verified" if confidence == "high" else "provisional" if confidence == "medium" else "manual_verification_required"
    return ExtractionResult(statement_type=statement, reporting_period="", source_type=source_type, metrics=tuple(metrics), exceptional_items=next((m.current for m in metrics if m.name == "exceptional_items"), None), overall_confidence=confidence, status=status, warnings=tuple(warnings))


def extract_pdf(path: str | Path) -> ExtractionResult:
    completed = subprocess.run(["pdftotext", "-layout", str(path), "-"], check=True, capture_output=True, text=True)
    initial = parse_pdf_text(completed.stdout)
    if initial.overall_confidence != "low" and not _looks_corrupted(completed.stdout):
        return initial
    if shutil.which("ocrmypdf") is None:
        return replace(initial, warnings=initial.warnings + ("OCR fallback unavailable: install ocrmypdf",))
    with NamedTemporaryFile(suffix=".pdf") as output:
        ocr = subprocess.run(
            ["ocrmypdf", "--force-ocr", "--deskew", "--quiet", str(path), output.name],
            capture_output=True,
            text=True,
        )
        if ocr.returncode != 0:
            return replace(initial, warnings=initial.warnings + (f"OCR fallback failed: {ocr.stderr.strip()}",))
        corrected = subprocess.run(["pdftotext", "-layout", output.name, "-"], check=True, capture_output=True, text=True)
    result = parse_pdf_text(corrected.stdout, source_type="pdf_ocr")
    return replace(result, warnings=result.warnings + ("Values obtained through OCR; cross-check before action",))
