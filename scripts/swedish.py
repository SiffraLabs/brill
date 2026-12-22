"""Mängdlägets JSON med provens ord: läsaren skriver engelska nycklar, proven är skrivna med svenska.

Varje engelsk nyckel har ett svenskt ord, och bytet gör inget annat: värdena, ordningen och det som inte är en
nyckel står kvar. Attributens namn (en egen ordlista per faktum) byts aldrig.
"""
NYCKLAR = {
    "set": "mangd", "targets": "mal", "target": "mal", "facts": "fakta", "errors": "fel", "code": "kod",
    "document": "dokument", "message": "om", "name": "namn", "is_tuple": "arTupel", "children": "barn",
    "context": "kontext", "entity": "foretag", "type": "slag", "instant": "tid", "start": "fran", "end": "till",
    "text": "varde", "content": "varde", "unit": "enhet", "numerators": "tal", "denominators": "namnare",
    "fraction": "brak", "numerator": "taljare", "denominator": "namnare", "decimals": "decimaler", "value": "tal",
    "lang": "sprak", "attributes": "attribut", "numerator_attributes": "taljarensAttribut",
    "denominator_attributes": "namnarensAttribut", "links": "lankar", "link_role": "lankroll", "arcrole": "bagroll",
    "order": "ordning", "from": "fran", "to": "till", "footnotes": "fotnoter", "role": "roll", "title": "titel",
}
ORAKNADE = {"attribut", "taljarensAttribut", "namnarensAttribut"}
SLAG = {"instant": "tidpunkt", "duration": "tidsrymd", "forever": "alltid"}
MEDLEM = {"typed": "typad", "explicit": "uttalad"}


def _medlemmar(v: object) -> object:
    """Dimensionerna i segment och scenario: [slag, dimension, medlem]."""
    if not isinstance(v, list):
        return v
    return [[MEDLEM.get(m[0], m[0]), *m[1:]] if isinstance(m, list) and m and isinstance(m[0], str) else m for m in v]


def svenska(v: object) -> object:
    """Samma JSON med provens nycklar."""
    if isinstance(v, list):
        return [svenska(x) for x in v]
    if not isinstance(v, dict):
        return v
    ut: dict[str, object] = {}
    for nyckel, varde in v.items():
        ny = NYCKLAR.get(nyckel, nyckel)
        if ny in ORAKNADE:
            ut[ny] = varde
        elif nyckel in ("segment", "scenario"):
            ut[ny] = _medlemmar(varde)
        elif ny == "slag" and isinstance(varde, str):
            ut[ny] = SLAG.get(varde, varde)
        else:
            ut[ny] = svenska(varde)
    return ut
