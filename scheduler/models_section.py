"""Section registry — the one model A0 added while unblocking (see AGENTS.md handoff).

The frozen contracts describe a session by `section_ids` strings and never define a
Section table, but A3's sections page ships a form that has to write somewhere.
This is the minimum registry that makes that page real: `Session.section_ids` stays
a list of codes (contract untouched), and a section row is the same code with the
semester/department it belongs to. Nothing here is read by the solver.
"""
from __future__ import annotations

from django.db import models


class Section(models.Model):
    code = models.CharField(max_length=32, unique=True)
    semester = models.CharField(max_length=16)
    department = models.CharField(max_length=32)

    class Meta:
        ordering = ("code",)
        indexes = [
            models.Index(fields=("department", "semester"), name="section_dept_sem_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.code} ({self.semester}/{self.department})"
