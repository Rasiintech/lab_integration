"""
lab_integration.api - endpoints called by the lab gateway.

POST /api/method/lab_integration.api.post_results
    analyzer   "AU480"                       (name of a Lab Analyzer)
    sample_id  "64823"                       (Lab Result.lab_ref)
    results    JSON list: [{"code": "097", "value": "136.8", "flags": ""}, ...]

POST /api/method/lab_integration.api.check_codes
    analyzer, codes (JSON list)  -> which codes are mapped to which template

Code -> template resolution:
    1. the analyzer's own Test Codes table (Lab Analyzer Test)
    2. fallback: Lab Test Template.machine_test == code (old setup, if that field exists)

Rules:
    - draft Lab Results (docstatus 0) are always updated
    - submitted ones (docstatus 1) only if the Lab Analyzer has "Update Submitted Lab Results" ticked,
      and only through Frappe's normal update-after-submit rules (fields with Allow on Submit)
    - cancelled ones (docstatus 2) are never touched
    - saves run as the calling (integration) user, so normal Lab Result permissions apply
    - every change is recorded as a comment on the Lab Result ("Results from AU480: Sodium: - -> 136.8")
"""
import json

import frappe
from frappe import _
from frappe.utils import cstr, now_datetime

CACHE_KEY = "lab_integration:analyzer"


# --------------------------------------------------------------------------- cache
def clear_analyzer_cache(analyzer=None):
    if analyzer:
        frappe.cache().hdel(CACHE_KEY, analyzer)
    else:
        frappe.cache().delete_key(CACHE_KEY)


def get_analyzer_config(analyzer):
    """Analyzer settings + code map, cached in Redis until the Lab Analyzer is saved."""
    cfg = frappe.cache().hget(CACHE_KEY, analyzer)
    if cfg is None:
        doc = frappe.get_doc("Lab Analyzer", analyzer)
        codes = {}
        for row in doc.test_codes:
            if row.enabled and row.machine_code and row.lab_test_template:
                codes.setdefault(row.machine_code.strip().lower(), []).append(row.lab_test_template)
        cfg = {
            "enabled": bool(doc.enabled),
            "result_types": [t for t in (doc.result_types or "").splitlines() if t.strip()],
            "update_submitted": bool(doc.get("update_submitted")),
            "codes": codes,
        }
        frappe.cache().hset(CACHE_KEY, analyzer, cfg)
    return cfg


def _fallback_templates(code):
    """Old setup: Lab Test Template.machine_test holds the code."""
    if not frappe.get_meta("Lab Test Template").has_field("machine_test"):
        return []
    return frappe.get_all("Lab Test Template", filters={"machine_test": code}, pluck="name")


def resolve_templates(cfg, code):
    return cfg["codes"].get(code.lower()) or _fallback_templates(code)


def _parse_list(value, label):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            frappe.throw(_("{0} must be a JSON list").format(label))
    if not isinstance(value, list):
        frappe.throw(_("{0} must be a list").format(label))
    return value


def _touch(analyzer, sample_id, problem=None):
    frappe.db.set_value(
        "Lab Analyzer",
        analyzer,
        {"last_seen": now_datetime(), "last_sample": sample_id, "last_error": problem or ""},
        update_modified=False,
    )


def _check_analyzer(analyzer):
    analyzer = cstr(analyzer).strip()
    if not analyzer or not frappe.db.exists("Lab Analyzer", analyzer):
        frappe.throw(_("Lab Analyzer {0} not found").format(frappe.bold(analyzer)), frappe.DoesNotExistError)
    return analyzer


# --------------------------------------------------------------------------- endpoints
@frappe.whitelist(methods=["POST"])
def post_results(analyzer, sample_id, results):
    if not frappe.has_permission("Lab Result", "write"):
        frappe.throw(_("Not permitted to update Lab Result"), frappe.PermissionError)

    analyzer = _check_analyzer(analyzer)
    sample_id = cstr(sample_id).strip()
    if not sample_id:
        frappe.throw(_("sample_id is required"))
    results = _parse_list(results, "results")

    cfg = get_analyzer_config(analyzer)
    out = {"status": "", "updated": [], "submitted": [], "unmapped": [], "not_on_result": []}
    if not cfg["enabled"]:
        out["status"] = "analyzer_disabled"
        return out

    # template name (lowercase) -> (code, value, template)
    wanted = {}
    for r in results:
        code = cstr(r.get("code")).strip()
        value = cstr(r.get("value")).strip()
        if not code or value == "":
            continue
        templates = resolve_templates(cfg, code)
        if not templates:
            out["unmapped"].append(code)
            continue
        for t in templates:
            wanted[t.strip().lower()] = (code, value, t)

    if not wanted:
        out["status"] = "no_mapping"
        _touch(analyzer, sample_id, _("No mapped codes for sample {0}: {1}").format(sample_id, ", ".join(out["unmapped"])))
        return out

    filters = {"lab_ref": sample_id}
    if cfg["result_types"]:
        filters["type"] = ["in", cfg["result_types"]]
    lab_results = frappe.get_all("Lab Result", filters=filters, fields=["name", "docstatus"])
    if not lab_results:
        out["status"] = "not_found"
        _touch(analyzer, sample_id, _("Lab Result not found for sample {0}").format(sample_id))
        return out

    used = set()
    out["errors"] = []
    updatable = [lr for lr in lab_results
                 if lr.docstatus == 0 or (lr.docstatus == 1 and cfg.get("update_submitted"))]
    for lr in lab_results:
        if lr not in updatable:
            if lr.docstatus == 1:
                out["submitted"].append(lr.name)
            continue
        doc = frappe.get_doc("Lab Result", lr.name)
        changes = []
        for row in doc.get("normal_test_items") or []:
            key = cstr(row.get("lab_test_name")).strip().lower()
            if key not in wanted:
                continue
            used.add(key)
            code, value, _t = wanted[key]
            old = cstr(row.get("result_value")).strip()
            if old != value:
                row.result_value = value
                changes.append(f"{row.get('lab_test_name')}: {old or '-'} -> {value}")
        if not changes:
            continue
        after_submit = doc.docstatus == 1
        try:
            doc.flags.lab_analyzer = analyzer
            doc.save()          # submitted docs: Frappe enforces Allow on Submit + permissions
        except (frappe.UpdateAfterSubmitError, frappe.PermissionError) as exc:
            frappe.local.message_log = []      # don't return the popup message to the gateway
            out["errors"].append({"name": doc.name, "error": cstr(exc) or exc.__class__.__name__})
            continue
        note = _(" (after submit)") if after_submit else ""
        doc.add_comment("Comment", _("Results from {0}{1}: {2}").format(analyzer, note, "; ".join(changes)))
        out["updated"].append({"name": doc.name, "changes": changes, "after_submit": after_submit})

    has_open = bool(updatable)
    if has_open:
        out["not_on_result"] = sorted({wanted[k][0] for k in wanted if k not in used})

    if out["updated"]:
        out["status"] = "updated"
    elif out["errors"]:
        out["status"] = "error"
    elif not has_open:
        out["status"] = "submitted"
    elif used:
        out["status"] = "unchanged"
    else:
        out["status"] = "no_matching_rows"

    problem = None
    if out["errors"]:
        problem = _("Sample {0}: could not update {1}").format(
            sample_id, "; ".join(f"{e['name']}: {e['error']}" for e in out["errors"]))
    elif out["status"] in ("no_matching_rows", "submitted"):
        problem = _("Sample {0}: {1}").format(sample_id, out["status"].replace("_", " "))
    elif out["unmapped"]:
        problem = _("Sample {0}: unmapped codes {1}").format(sample_id, ", ".join(out["unmapped"]))
    _touch(analyzer, sample_id, problem)
    return out


@frappe.whitelist()
def check_codes(analyzer, codes):
    """For the gateway's --check-mapping: which codes resolve to which template."""
    analyzer = _check_analyzer(analyzer)
    cfg = get_analyzer_config(analyzer)
    report = []
    for code in _parse_list(codes, "codes"):
        code = cstr(code).strip()
        own = cfg["codes"].get(code.lower())
        if own:
            report.append({"code": code, "templates": own, "source": "Lab Analyzer"})
        else:
            fb = _fallback_templates(code)
            report.append({"code": code, "templates": fb, "source": "machine_test" if fb else ""})
    return report
