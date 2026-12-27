# SPDX-License-Identifier: MIT
# Author: Abu Samet Ibna Haque
"""baki-khata-guard: offline audit of a Bangladeshi shop baki khata."""
from .core import (
    AuditResult,
    Customer,
    CustomerResult,
    Entry,
    audit,
    audit_from_csv,
    mask_phone,
    normalize_phone,
    read_customers,
    read_entries,
    reminder_drafts,
)

__version__ = "0.1.0"
__all__ = [
    "AuditResult", "Customer", "CustomerResult", "Entry", "audit",
    "audit_from_csv", "mask_phone", "normalize_phone", "read_customers",
    "read_entries", "reminder_drafts", "__version__",
]
