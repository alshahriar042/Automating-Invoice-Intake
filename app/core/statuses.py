"""Lifecycle status values for an invoice.

StrEnum members ARE plain strings: they are stored in the existing String
columns unchanged, compare equal to the literals templates and JSON payloads
already use, and serialise identically. Using the enums in code removes
typo-prone string literals without changing any persisted value.
"""
from enum import StrEnum


class ExtractionStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ValidationStatus(StrEnum):
    PENDING = "PENDING"
    PASSED = "PASSED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    FAILED = "FAILED"


class ReviewStatus(StrEnum):
    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class RegistrationStatus(StrEnum):
    NOT_REGISTERED = "NOT_REGISTERED"
    REGISTERING = "REGISTERING"
    REGISTERED = "REGISTERED"
    FAILED = "FAILED"
