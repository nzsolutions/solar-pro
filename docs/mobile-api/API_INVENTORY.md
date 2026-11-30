# SolarPro Mobile API Inventory — Employee Activity & Photo Workflow

> **Verification Basis:** Generated directly by inspecting `apps/api/urls.py`, `apps/api/views.py`, `solarpro_core/urls.py`, `apps/operations/models.py`, and `apps/masters/models.py`.  
> **Base Path:** `<BASE_URL>/api/` (from `solarpro_core/urls.py`: `path('api/', include('apps.api.urls'))`).

---

## 1. Summary Classification

| Classification | Count | Endpoints |
|---|---|---|
| **Existing, Modified (Activity Execution Core)** | 4 | `/api/start-activity-instance`, `/api/upload-activity-photo`, `/api/submit-activity-form`, `/api/complete-activity-instance` |
| **Existing, Unchanged (Activity Read & Exception Flow)** | 5 | `/api/get-employee-activities`, `/api/get-activity-instance-detail`, `/api/get-activity-form-schema`, `/api/report-activity-issue`, `/api/get-employee-activity-history` |
| **Related (Unchanged, Auth & Supporting Context)** | 7 | `/api/login`, `/api/password/send-otp`, `/api/password/validate-otp`, `/api/password/reset`, `/api/get-project-by-employee-id`, `/api/get-dynamic-forms`, `/api/submit-form` |
| **Newly Introduced** | 0 | None (all workflow fixes were applied to existing endpoints) |

---

## 2. Activity Execution & Photo Workflow Endpoints (Core Scope)

| # | Endpoint | HTTP Method(s) | View Function (`apps/api/views.py`) | Classification | Auth / Access Control | Integration Priority |
|---|---|---|---|---|---|---|
| 1 | `/api/get-employee-activities` | `GET` or `POST` *(no method restriction enforced)* | `get_employee_activities` | Existing, Unchanged | `_resolve_employee_auth` (via `authenticate_employee_request`); filters strictly to `assigned_employee = emp` or unassigned instances on accessible projects | **P0 – Required** |
| 2 | `/api/get-activity-instance-detail` | `GET` or `POST` *(no method restriction enforced)* | `get_activity_instance_detail` | Existing, Unchanged | `authenticate_employee_request` + project check (`assigned_employee`, `site_manager`, or `field_staff`) | **P0 – Required** |
| 3 | `/api/get-activity-form-schema` | `GET` or `POST` *(no method restriction enforced)* | `get_activity_form_schema` | Existing, Unchanged | `authenticate_employee_request` *(note: does not call `check_activity_access`)* | **P1 – Required when form attached** |
| 4 | `/api/start-activity-instance` | `POST` | `start_activity_instance` | **Existing, Modified** | `authenticate_activity_employee` + `check_activity_access` (`403` on unauthorized/spoofed ID) | **P1 – Optional if uploading Before photo directly** |
| 5 | `/api/upload-activity-photo` | `POST` (`multipart/form-data`) | `upload_activity_photo` | **Existing, Modified** | `authenticate_activity_employee` + `check_activity_access` (`403` on unauthorized/spoofed ID) | **P0 – Required** |
| 6 | `/api/submit-activity-form` | `POST` (`application/json` or form) | `submit_activity_form` | **Existing, Modified** | `authenticate_activity_employee` + `check_activity_access` (`403` on unauthorized/spoofed ID) | **P1 – Required when checklist form attached** |
| 7 | `/api/complete-activity-instance` | `POST` | `complete_activity_instance` | **Existing, Modified** | `authenticate_activity_employee` + `check_activity_access` (`403` on unauthorized/spoofed ID) | **P0 – Required** |
| 8 | `/api/report-activity-issue` | `POST` | `report_activity_issue` | Existing, Unchanged | `authenticate_employee_request` *(note: does not call `check_activity_access`)* | **P1 – Exception Handling** |
| 9 | `/api/get-employee-activity-history` | `GET` or `POST` *(no method restriction enforced)* | `get_employee_activity_history` | Existing, Unchanged | `authenticate_employee_request` (filters by `submitted_by=employee` / `reported_by=employee`) | **P2 – History View** |

---

## 3. Related Mobile Application Endpoints (Supporting / Context)

These endpoints are **existing and unchanged** in `apps/api/urls.py` and `apps/api/views.py`.

| # | Endpoint | HTTP Method(s) | View Function | Classification | Auth Requirement | Mobile Role |
|---|---|---|---|---|---|---|
| 10 | `/api/login` | `POST` | `login` | Related, Unchanged | Public (`username`, `password`); verifies employee credentials & active status; returns employee `id` (no cookie session or token created) | **P0 – Login / Obtain `employee.id`** |
| 11 | `/api/password/send-otp` | `POST` | `send_otp` | Related, Unchanged | Public (`email`); sends 6-digit OTP | **P2 – Password Recovery** |
| 12 | `/api/password/validate-otp` | `POST` | `validate_otp` | Related, Unchanged | Public (`email`, `otp`) | **P2 – Password Recovery** |
| 13 | `/api/password/reset` | `POST` | `reset_password` | Related, Unchanged | Public (`email`, `otp`, `password`) | **P2 – Password Recovery** |
| 14 | `/api/get-project-by-employee-id` | `POST` | `get_projects_by_employee_id` | Related, Unchanged | `employee_id` in payload; returns projects where employee is `site_manager` or in `field_staff` (used for project filter dropdown) | **P1 – Project Filter Context** |
| 15 | `/api/get-dynamic-forms` | `GET` / `POST` | `get_dynamic_forms` | Related, Unchanged | Optional `emp_id`, `project_id`, `company_id` (checks project membership if `emp_id` + `project_id` supplied) | **P2 – Standalone Forms** |
| 16 | `/api/submit-form` | `POST` | `submit_form` | Related, Unchanged | `emp_id`, `form_id`, `submission_data` (standalone `DynamicForm` submission, separate from `ProjectActivityInstance` workflow) | **P2 – Standalone Forms** |

> **Other Mobile Endpoints Present in `apps/api/urls.py` (Outside Activity Workflow):**  
> `/api/get-employee-profile`, `/api/update-employee-profile`, `/api/punch-in`, `/api/punch-out`, `/api/get-expenses`, `/api/add-expense`, `/api/get-expense-categories`, `/api/get-employee-expenses`, `/api/get-stock-by-project-id`, `/api/get-employee-submissions/<int:emp_id>`, `/api/employee-graph-analytics`, `/api/apply-leave`, `/api/get-employee-leaves`, and Firebase test routes (`/api/test-firebase`, `/api/test-topic-push`, `/api/test-token-push`, `/api/send-employee-notification`).

---

## 4. Authentication Overview Across Activity APIs

- **Mechanism:** No JWT, Bearer token, or API key exists. `/api/login` returns `data.id` (the employee's primary key) without establishing a Django session cookie or issuing a token.
- **Stateless Mobile Usage:** All activity endpoints are `@csrf_exempt` and accept `emp_id` or `employee_id` via query string (`GET`), form fields (`POST multipart/form-data`), or JSON body (`POST application/json`).
- **Session Enforcement (When Cookie Session Exists):** `_resolve_employee_auth` checks `request.session.get('user_id')` (when `is_admin != 1`). If a valid employee session cookie is present, any mismatching `emp_id` / `employee_id` is rejected with `403`.
- **Security Limitation:** See [EMPLOYEE_ACTIVITY_API.md](file:///e:/solar-pross/solar-pro/docs/mobile-api/EMPLOYEE_ACTIVITY_API.md#7-authentication-and-security-limitations) for the critical warning regarding raw `emp_id` identity in stateless requests.
