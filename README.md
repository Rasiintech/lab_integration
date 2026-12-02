# Lab Integration (Frappe app)

Frappe v14 app used by the **Lab Gateway** service.

## What it adds
- **Lab Analyzer** (DocType): one record per analyzer (e.g. AU480), with its **Test Codes** table.
- **Lab Analyzer Test** (child table): Machine Code (e.g. `097`) → Lab Test Template (e.g. Sodium).
- **Role** "Lab Analyzer Manager": can create and edit analyzers and their codes.
- **API** `lab_integration.api.post_results`: the gateway sends one sample; the app finds the Lab Result
  (`lab_ref` = sample ID) and fills `normal_test_items[].result_value`.
- **API** `lab_integration.api.check_codes`: used by `lab_gateway.py --check-mapping`.

## Depends on (not created here)
- `Lab Test Template` doctype
- `Lab Result` doctype with `lab_ref`, `type`, and child table `normal_test_items` (`lab_test_name`, `result_value`)

## Matching
1. Analyzer's own Test Codes table.
2. Fallback: `Lab Test Template.machine_test` (old setup), so existing machines keep working.

Only draft Lab Results are changed. Each change is added as a comment on the Lab Result.
