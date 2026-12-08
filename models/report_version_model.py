"""Every version of a report, kept.

A regeneration used to overwrite the project's one Report row, so the file the client had
downloaded before (version 1) was gone the moment version 2 was built. Each finished run now
leaves a row here with EVERYTHING its Excel and Word files are built from: the stored input
answers, the financial model JSON, the on-screen preview and the project's own fields. An
older version's files are rebuilt from that snapshot on download, without any AI call, so
v1 and v2 can both be downloaded and compared (the report audit works off those files).

The row also says what that run did: which deliverables it changed (Excel / Word), the
user's instructions, which input cells moved, and which AI calls it made. That is the audit
trail of a regeneration.

A new table, so Base.metadata.create_all creates it; no ALTER needed.
"""
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text

from database import Base


class ReportVersion(Base):
    __tablename__ = "report_versions"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    version_no = Column(Integer, nullable=False)          # 1, 2, 3 ... per project
    created_at = Column(DateTime, default=datetime.utcnow)
    created_by = Column(Integer, nullable=True)           # user id that ran it (None = backfill)

    # What the run was asked to change: "excel,word", "excel", "word", or "original" for a
    # version 1 recorded from a report generated before versions existed.
    targets = Column(String, nullable=True)
    instructions = Column(Text, nullable=True)
    # JSON: {"ai_calls": [...], "changed_cells": {...}, "notes": [...], "based_on": n}
    audit = Column(Text, nullable=True)

    # The snapshot the files are rebuilt from.
    answers = Column(Text, nullable=True)                 # questionnaire answers JSON
    financial_model = Column(Text, nullable=True)         # Report.financial_model
    report_content = Column(Text, nullable=True)          # Report.report_content
    financial_format = Column(String, nullable=True)
    project_fields = Column(Text, nullable=True)          # JSON of the project's columns
