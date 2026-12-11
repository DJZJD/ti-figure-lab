"""Evidence-based screening of conventional versus additive/powder processing."""
import re


NONCONVENTIONAL = (
    "selective laser melting",
    "laser powder bed fusion",
    "electron beam melting",
    "directed energy deposition",
    "wire arc additive",
    "additive manufacturing",
    "powder metallurgy",
    "spark plasma sintering",
    "cold spray",
    "metal injection molding",
    "laser cladding",
    "3d printing",
)

CONVENTIONAL_MELT = (
    "vacuum arc remelt",
    "vacuum arc melting",
    "vacuum consumable arc",
    "vacuum induction melt",
    "ingot",
    "as-cast",
)

WROUGHT = (
    "hot rolled",
    "hot-rolled",
    "forged",
    "forging",
    "billet",
    "bar stock",
    "rolled plate",
    "rolled sheet",
    "extruded",
)


def _normalize(text):
    return re.sub(r"\s+", " ", text or "").casefold()


def _hits(text, terms):
    found = []
    for term in terms:
        for match in re.finditer(re.escape(term), text):
            start = max(0, match.start() - 110)
            end = min(len(text), match.end() + 150)
            found.append({
                "term": term,
                "evidence": text[start:end].strip(),
            })
            break
    return found


def classify_material_source(text):
    normalized = _normalize(text)
    nonconventional = _hits(normalized, NONCONVENTIONAL)
    conventional = _hits(normalized, CONVENTIONAL_MELT)
    wrought = _hits(normalized, WROUGHT)
    if nonconventional and (conventional or wrought):
        status = "mixed_or_conflicting_evidence"
    elif nonconventional:
        status = "explicit_additive_or_powder"
    elif conventional:
        status = "explicit_conventional"
    elif wrought:
        status = "likely_conventional_wrought"
    else:
        status = "unclear"
    return {
        "status": status,
        "nonconventional_evidence": nonconventional,
        "conventional_melt_evidence": conventional,
        "wrought_evidence": wrought,
        "review_required": status in {
            "mixed_or_conflicting_evidence",
            "likely_conventional_wrought",
            "unclear",
        },
    }
