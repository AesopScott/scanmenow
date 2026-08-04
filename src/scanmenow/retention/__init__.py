"""Retention engine — evaluate and apply data-class retention windows to files."""

from scanmenow.retention.policy import (
    RetentionPolicy,
    default_policy,
    load_policy,
)
from scanmenow.retention.evaluator import (
    RetentionDecision,
    RetentionReport,
    evaluate_retention,
)
from scanmenow.retention.stamp import read_stamp, stamp_file

__all__ = [
    "RetentionPolicy",
    "default_policy",
    "load_policy",
    "RetentionDecision",
    "RetentionReport",
    "evaluate_retention",
    "read_stamp",
    "stamp_file",
]
