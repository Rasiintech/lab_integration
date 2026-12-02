import frappe
from frappe import _
from frappe.model.document import Document


class LabAnalyzer(Document):
    def validate(self):
        self.analyzer_name = (self.analyzer_name or "").strip()
        self.result_types = "\n".join(
            t.strip() for t in (self.result_types or "").splitlines() if t.strip()
        )
        self.validate_test_codes()

    def validate_test_codes(self):
        seen = {}
        for row in self.test_codes:
            row.machine_code = (row.machine_code or "").strip()
            if not row.machine_code:
                frappe.throw(_("Row {0}: Machine Code is required").format(row.idx))
            key = row.machine_code.lower()
            if key in seen:
                frappe.throw(
                    _("Row {0}: Machine Code {1} is already used in row {2}").format(
                        row.idx, frappe.bold(row.machine_code), seen[key]
                    )
                )
            seen[key] = row.idx

    def on_update(self):
        from lab_integration.api import clear_analyzer_cache

        clear_analyzer_cache(self.name)

    def on_trash(self):
        from lab_integration.api import clear_analyzer_cache

        clear_analyzer_cache(self.name)

    def after_rename(self, old, new, merge=False):
        from lab_integration.api import clear_analyzer_cache

        clear_analyzer_cache(old)
        clear_analyzer_cache(new)
