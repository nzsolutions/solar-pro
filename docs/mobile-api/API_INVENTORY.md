# SolarPro Mobile API Inventory — New & Modified Endpoints Only

> **Production Base URL:** `https://solar.softfeedagro.com/`  
> **Verification Scope:** Compared `HEAD` (`jay/feature`) against `origin/main` in `apps/api/urls.py` and `apps/api/views.py`.  
> **Summary:** **0 Newly Introduced APIs** | **4 Modified APIs** *(All unchanged APIs are intentionally excluded from this inventory.)*

---

## New & Modified APIs

| # | API Name | HTTP Method | Full Production URL | View Function (`apps/api/views.py`) | Status | Exact Changes Implemented |
|---|---|---|---|---|---|---|
| 1 | Start Activity Instance | `POST` | `https://solar.softfeedagro.com/api/start-activity-instance` | `start_activity_instance` | **Modified** | • Replaced `authenticate_employee_request` with `authenticate_activity_employee` (`_resolve_employee_auth`), returning `403` on session/`emp_id` spoofing or conflicting `emp_id` & `employee_id`.<br>• Added `check_activity_access(employee, inst)` (`403` if assigned to another employee or non-project member on unassigned instance).<br>• Added strict integer parsing for `instance_id` (`422` on non-integer).<br>• Added terminal/exception state guard rejecting `Unable to Complete`, `Exception Reported`, `Under Review`, and `Rejected` (`400`, alongside existing `Completed`).<br>• Standardized `400`/`403`/`422` error responses with `status`, `success`, `error`, and `message`. |
| 2 | Upload Activity Photo | `POST` (`multipart/form-data`) | `https://solar.softfeedagro.com/api/upload-activity-photo` | `upload_activity_photo` | **Modified** | • Added `authenticate_activity_employee` and `check_activity_access(employee, inst)` (`403`).<br>• Added strict integer parsing for `instance_id` (`422`).<br>• Removed silent default/fallback of `photo_stage` to `'Before'`; requires `photo_stage` in `{'Before', 'After', 'Intermediate'}` (case-insensitive, trimmed), returning `422` if missing or invalid.<br>• Enforced sequence rule: `After` and `Intermediate` require at least one existing `Before` photo on the same instance (`422` before file write).<br>• Restricted `Pending` → `In Progress` status transition exclusively to `Before` uploads; `After`/`Intermediate` preserve existing status; uploads on terminal/exception states rejected with `400`.<br>• Added `Decimal` validation for `latitude`/`longitude` (`422`), `transaction.atomic()` with `select_for_update()`, and cleanup of newly created file if DB save fails.<br>• Extended `201` response with `status: true`, `instance_id`, `activity_status`, and `photo` fields (`photo_stage`, `capture_timestamp`, `latitude`, `longitude`) while preserving existing keys. |
| 3 | Submit Activity Form | `POST` | `https://solar.softfeedagro.com/api/submit-activity-form` | `submit_activity_form` | **Modified** | • Added `authenticate_activity_employee` (`403` on session/`emp_id` spoofing or conflicting identifiers).<br>• Added `check_activity_access(employee, inst)` (`403` when unauthorized for the instance).<br>• Added strict integer parsing for `instance_id` (`422` on non-integer). |
| 4 | Complete Activity Instance | `POST` | `https://solar.softfeedagro.com/api/complete-activity-instance` | `complete_activity_instance` | **Modified** | • Added `authenticate_activity_employee` and `check_activity_access(employee, inst)` (`403`).<br>• Added strict integer parsing for `instance_id` (`422`).<br>• Added completion state guards rejecting `Completed`, `Unable to Complete`, `Exception Reported`, `Under Review`, and `Rejected` with `400` without modifying timestamps or remarks.<br>• Replaced incomplete photo check with 3-tier authoritative `get_activity_photo_requirements(inst)`: (1) Active `ActivityFormConfiguration` → `ActivityFormPhotoSetting` respecting `enable_photo_capture`; (2) `ProjectActivity.form.form_schema['photo_settings']` respecting `enable_photo_capture`; (3) Legacy `ActivityMaster.photo_required`.<br>• Enforced captured vs. required count error messages (`422`) and single atomic timestamp capture (`submitted_at` & `actual_completion_time`). |

---

## Internal Helper Changes Supporting the Modified APIs (`apps/api/views.py`)

No new URL routes were added to `apps/api/urls.py`. The four modified endpoints share these internal helper functions added/updated in `apps/api/views.py`:

- `_activity_error_response(message, status_code)` — Builds consistent JSON error payloads containing `status`, `success`, `error`, and `message`.
- `_resolve_employee_auth(request)` / `authenticate_activity_employee(request)` — Resolves employee from non-admin session (`request.session['user_id']`) or stateless `emp_id`/`employee_id`, enforcing active status and rejecting session spoofing or conflicting IDs with `403`. (`authenticate_employee_request` now delegates to `_resolve_employee_auth`.)
- `check_activity_access(employee, inst)` — Enforces object-level ownership (`inst.assigned_employee_id == employee.id`, or `project.site_manager` / `project.field_staff` when `assigned_employee_id is None`).
- `get_activity_photo_requirements(inst)` — Resolves `(before_required, after_required, min_before, min_after)` across `ActivityFormPhotoSetting`, `form_schema['photo_settings']`, and `ActivityMaster.photo_required`.
