"""Search scope (contracts §5-A, CONFIRMED 2026-11-05).

Scope values come from the Action Item's ``product_code`` / ``lot_code`` / ``change_number``.
A NULL scope value means "no restriction" for that field; otherwise a document passes when
``document value = scope value OR document value IS NULL``. Approval status, disclosure class,
validity, department and owner are deliberately *not* part of the scope (§5-A judgement boundary).
"""

from dataclasses import dataclass

SCOPE_FIELDS = ("product_code", "lot_code", "change_number")

# Gold Set ``metadata_filters`` keys that correspond to the contract scope. Any other key
# (e.g. ``document_role``, ``approval_status``) is not applied and is reported as excluded.
GOLD_SCOPE_KEYS = {"product_id": "product_code", "lot_id": "lot_code", "change_id": "change_number"}


@dataclass(frozen=True)
class Scope:
    product_code: str | None = None
    lot_code: str | None = None
    change_number: str | None = None

    def allows(self, document) -> bool:
        for field in SCOPE_FIELDS:
            wanted = getattr(self, field)
            value = getattr(document, field)
            if wanted is not None and value is not None and value != wanted:
                return False
        return True

    def as_dict(self) -> dict:
        return {field: getattr(self, field) for field in SCOPE_FIELDS}


UNRESTRICTED = Scope()


def scope_from_gold(filters) -> tuple[Scope, tuple[str, ...]]:
    """Map a Gold ``metadata_filters`` label to the contract scope; return (scope, not-applied keys)."""
    values, excluded = {}, []
    for key, value in (filters or ()):
        if key in GOLD_SCOPE_KEYS:
            values[GOLD_SCOPE_KEYS[key]] = value
        else:
            excluded.append(key)
    return Scope(**values), tuple(sorted(excluded))
