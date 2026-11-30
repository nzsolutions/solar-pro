# SolarPro Mobile API Reference — Employee Activity & Before/After Photo Workflow

> **Source of Truth:** Verified directly against `apps/api/urls.py`, `apps/api/views.py`, `solarpro_core/urls.py`, `solarpro_core/settings.py`, `apps/operations/models.py`, `apps/masters/models.py`, and `apps/masters/form_builder_service.py`.  
> **Base URL:** `<BASE_URL>/api/` (for example, `http://127.0.0.1:8000/api/` in local dev).

---

## Table of Contents

1. [End-to-End Mobile Workflow Guide (Before → Work → After → Complete)](#1-end-to-end-mobile-workflow-guide)
2. [API Workflow Sequence Diagram](#2-api-workflow-sequence-diagram)
3. [Activity Status Reference & State Transitions](#3-activity-status-reference--state-transitions)
4. [Authentication & Security Documentation (Important)](#4-authentication--security-documentation)
5. [Photo Requirement Precedence Rules](#5-photo-requirement-precedence-rules)
6. [Endpoint Reference](#6-endpoint-reference)
   - [6.1 Employee Login (`/api/login`)](#61-employee-login)
   - [6.2 Get Projects by Employee ID (`/api/get-project-by-employee-id`)](#62-get-projects-by-employee-id)
   - [6.3 Get Employee Activities (`/api/get-employee-activities`)](#63-get-employee-activities)
   - [6.4 Get Activity Instance Detail (`/api/get-activity-instance-detail`)](#64-get-activity-instance-detail)
   - [6.5 Get Activity Form Schema (`/api/get-activity-form-schema`)](#65-get-activity-form-schema)
   - [6.6 Start Activity Instance (`/api/start-activity-instance`)](#66-start-activity-instance)
   - [6.7 Upload Activity Photo (`/api/upload-activity-photo`)](#67-upload-activity-photo)
   - [6.8 Submit Activity Form (`/api/submit-activity-form`)](#68-submit-activity-form)
   - [6.9 Complete Activity Instance (`/api/complete-activity-instance`)](#69-complete-activity-instance)
   - [6.10 Report Activity Issue (`/api/report-activity-issue`)](#610-report-activity-issue)
   - [6.11 Get Employee Activity History (`/api/get-employee-activity-history`)](#611-get-employee-activity-history)
   - [6.12 Standalone Dynamic Form APIs (Note)](#612-standalone-dynamic-form-apis)
7. [Developer Integration Examples (cURL & Optional React Native)](#7-developer-integration-examples)
8. [Verified Inconsistencies & Backend Gaps](#8-verified-inconsistencies--backend-gaps)

---

## 1. End-to-End Mobile Workflow Guide

The required execution lifecycle operates on a single **`ProjectActivityInstance`** record (`instance_id`), with all uploaded photos stored in `ProjectActivityPhoto` linked to that same `instance_id`.

### Step 1: Fetch Assigned Activities
- Call `GET /api/get-employee-activities?emp_id=<id>` (optionally filtering by `project_id`, `status`, or `date`).
- Returns all `ProjectActivityInstance` rows explicitly assigned to the employee, plus unassigned (`assigned_employee=None`) occurrences in projects where the employee is `site_manager` or listed in `project.field_staff`.
- Each item exposes `id` (`instance_id`), `status` (`Pending`, `In Progress`, `Completed`, etc.), `photo_required` (boolean from `ActivityMaster`), `photos_uploaded` (count), `form_id`, and timestamps.

### Step 2: Fetch Activity Details & Form Schema
- Call `GET /api/get-activity-instance-detail?emp_id=<id>&instance_id=<instance_id>`.
- Returns full activity and project metadata, `assigned_employee_id`/`assigned_employee_name`, current `status`, already uploaded `photos[]` (grouped by `stage`: `Before`, `After`, `Intermediate`), `issues[]`, `submission_data`, and `photo_rules` (from `ActivityFormConfiguration.photo_settings`, if present).
- If `form_id` is non-null, optionally call `GET /api/get-activity-form-schema?emp_id=<id>&instance_id=<instance_id>` to retrieve `form.form_schema` and `form.builder_fields`.

### Step 3: Start Activity (Explicit vs. Automatic)
- **Option A (Explicit Start):** Call `POST /api/start-activity-instance` before capturing the Before photo. Status transitions `Pending` → `In Progress`, `actual_start_time` is recorded, and if the instance was unassigned, `assigned_employee` is claimed by the calling employee.
- **Option B (Automatic on Before Photo Upload):** Uploading a `Before` photo via `POST /api/upload-activity-photo` while status is `Pending` **automatically transitions `Pending` → `In Progress`** and sets `actual_start_time`.
- **Recommendation:** If an activity is unassigned (`assigned_employee_id == null`), calling `/api/start-activity-instance` first ensures the employee claims `assigned_employee_id` explicitly before uploading evidence. For already assigned activities, calling `/api/start-activity-instance` is optional if the app proceeds straight to Before photo capture.

### Step 4: Upload Before Photo
- Call `POST /api/upload-activity-photo` (`multipart/form-data`) with `photo_stage=Before`, `instance_id`, `emp_id`, `photo` file, and optional `latitude`, `longitude`, `capture_timestamp`.
- **Verified Behavior:**
  - `photo_stage` is normalized case-insensitively (`before` → `Before`). Missing/invalid stages return **HTTP `422`**.
  - On `Pending` instances, a successful `Before` upload persists the image under `<MEDIA_ROOT>/activity_photos/` and atomically updates `inst.status = "In Progress"` and `inst.actual_start_time` (if not already set).
  - On `In Progress` instances (e.g., already started, or uploading additional Before photos), `In Progress` and the original `actual_start_time` are preserved.
  - Response returns `"status": true`, `"instance_id"`, `"activity_status": "In Progress"`, and `"photo": { ... }`.
  - **File size/format:** The backend does **not** enforce file-size caps or MIME validation in Python (extensions default to `.jpg` if missing).

### Step 5: Perform Work & Upload Intermediate Photos (Optional)
- While work is in progress, the mobile app may upload progress photos with `photo_stage=Intermediate` to `POST /api/upload-activity-photo` using the same `instance_id`.
- **Sequence Rule:** At least one `Before` photo must already exist on the instance; otherwise the backend rejects with **HTTP `422`**.
- **Status Rule:** Preserves the existing `In Progress` status (does **not** transition `Pending` → `In Progress`).

### Step 6: Upload After Photo
- Call `POST /api/upload-activity-photo` (`multipart/form-data`) with `photo_stage=After`, the **same `instance_id`**, `emp_id`, and `photo` file.
- **Sequence Rule:** Backend verifies `inst.photos.filter(photo_stage='Before').exists()`. If no `Before` photo exists on this instance, the upload is rejected **before writing the file** with **HTTP `422`**:
  - `"Before photo must be uploaded before uploading After photo."`
- **Status Rule:** Preserves `In Progress` status and returns `"activity_status": "In Progress"`.

### Step 7: Submit Activity Form (When Form Attached)
- If the activity has an attached dynamic form (`form_id != null`), call `POST /api/submit-activity-form` with `emp_id`, `instance_id`, and `submission_data` (JSON object).
- Persists a `FormSubmission` record (evaluating flag rules via `evaluate_form_submission`), evaluates `ActivityFormService` validation/exception rules if configured, and links `inst.form_submission`, `inst.submission_data`, and `inst.validation_result`.

### Step 8: Complete Activity
- Call `POST /api/complete-activity-instance` with `emp_id`, `instance_id`, and optional `remarks`.
- Backend performs:
  1. Object-level authorization check (`403` if unauthorized).
  2. Terminal/exception state guard (`400` if already `Completed`, `Unable to Complete`, `Exception Reported`, `Under Review`, or `Rejected`).
  3. Authoritative photo requirement resolution (`get_activity_photo_requirements`). Counts persisted `Before` and `After` records on the instance. If a required stage has 0 photos, returns **HTTP `422`** with captured vs. required counts.
- Only after all checks pass does the backend set `status = "Completed"`, `submitted_by`, `submitted_at`, `actual_completion_time`, and `completion_remarks`.
- **Idempotency / Re-completion:** Calling `/api/complete-activity-instance` a second time on an already `Completed` activity is rejected with **HTTP `400`** (`"Activity is already completed."`), preserving original completion timestamps and remarks.

> **Exception / Inability Alternative:** If the employee cannot finish the task, call `POST /api/report-activity-issue` instead of completing. The backend records a `ProjectActivityIssue` and changes `inst.status` to `"Unable to Complete"`.

---

## 2. API Workflow Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor Mobile as Mobile App
    participant API as Django API (/api/*)
    participant DB as Database (ProjectActivityInstance / Photo)
    participant FS as Media Storage (/media/activity_photos/)

    %% 1. Fetch Activities
    Mobile->>API: GET /api/get-employee-activities?emp_id=E
    API->>DB: Query assigned or unassigned accessible instances
    DB-->>API: ProjectActivityInstance list
    API-->>Mobile: 200 OK { data: [{ id, status: "Pending", photo_required, ... }] }

    %% 2. Fetch Details
    Mobile->>API: GET /api/get-activity-instance-detail?emp_id=E&instance_id=I
    API->>DB: Load instance, photos, issues, photo_settings
    API-->>Mobile: 200 OK { data: { status, photo_rules, photos, ... } }

    %% 3. Optional Start
    opt Explicit Start (Recommended if unassigned)
        Mobile->>API: POST /api/start-activity-instance { emp_id: E, instance_id: I }
        API->>API: check_activity_access(E, I)
        API->>DB: Update status="In Progress", actual_start_time=now
        API-->>Mobile: 200 OK { status: "In Progress", actual_start_time }
    end

    %% Failure Path: After before Before
    rect rgb(255, 235, 238)
        Mobile->>API: POST /api/upload-activity-photo (photo_stage="After", no Before yet)
        API->>DB: Check photos(photo_stage="Before").exists() -> False
        API-->>Mobile: 422 Unprocessable Entity ("Before photo must be uploaded before uploading After photo.")
    end

    %% 4. Before Photo
    Mobile->>API: POST /api/upload-activity-photo (photo_stage="Before", photo, GPS)
    API->>API: check_activity_access(E, I) & validate stage
    API->>FS: Write act_{I}_before_{uuid}.jpg
    API->>DB: Create ProjectActivityPhoto("Before"); if Pending -> status="In Progress"
    API-->>Mobile: 201 Created { status: true, instance_id: I, activity_status: "In Progress", photo }

    %% 5. After Photo
    Mobile->>API: POST /api/upload-activity-photo (photo_stage="After", photo, GPS)
    API->>DB: Check Before exists -> True
    API->>FS: Write act_{I}_after_{uuid}.jpg
    API->>DB: Create ProjectActivityPhoto("After"); preserve status="In Progress"
    API-->>Mobile: 201 Created { status: true, instance_id: I, activity_status: "In Progress", photo }

    %% 6. Form Submission
    opt Form Attached (form_id != null)
        Mobile->>API: POST /api/submit-activity-form { emp_id: E, instance_id: I, submission_data }
        API->>DB: Create FormSubmission & save validation_result on instance
        API-->>Mobile: 200 OK { success: true, submission_id, validation_result }
    end

    %% Failure Path: Missing Required Photo on Complete
    rect rgb(255, 243, 224)
        Mobile->>API: POST /api/complete-activity-instance (when required After missing)
        API->>DB: Resolve photo requirements & count Before/After
        API-->>Mobile: 422 Unprocessable Entity (captured: 0, required: 1)
    end

    %% 7. Complete Activity
    Mobile->>API: POST /api/complete-activity-instance { emp_id: E, instance_id: I, remarks }
    API->>API: check_activity_access(E, I) & state guards
    API->>DB: Verify Before/After counts >= required; update status="Completed"
    API-->>Mobile: 200 OK { success: true, instance_id: I, status: "Completed", completed_at }
```

---

## 3. Activity Status Reference & State Transitions

Verified directly from `ProjectActivityInstance.STATUS_CHOICES` in `apps/operations/models.py` (lines 175–183), `apps/api/views.py`, and `apps/operations/views.py` (`project_activity_review_issue`).

| Status | Meaning | Backend-Verified Allowed Mobile Actions | Recommended Mobile UI Behavior |
|---|---|---|---|
| `Pending` | Scheduled occurrence, work not started yet | • `start-activity-instance` → transitions to `In Progress`<br>• `upload-activity-photo` (`Before`) → transitions to `In Progress`<br>• `submit-activity-form`<br>• `complete-activity-instance` *(only succeeds if 0 photos are required)*<br>• `report-activity-issue` → transitions to `Unable to Complete`<br>• `After`/`Intermediate` upload rejected (`422`) | Show **Start Activity** / **Capture Before Photo** and **Report Issue** actions. |
| `In Progress` | Work started (`actual_start_time` set) | • `upload-activity-photo` (`Before`, `Intermediate`, `After`) → preserves `In Progress`<br>• `submit-activity-form`<br>• `complete-activity-instance` → transitions to `Completed` (if required photos exist)<br>• `report-activity-issue` → transitions to `Unable to Complete` | Show uploaded photos, allow **Intermediate**/**After** capture, checklist form, **Complete**, or **Report Issue**. |
| `Completed` | Work completed and submitted | • Read-only (`get-activity-instance-detail`, `get-employee-activity-history`)<br>• `start`, `upload-activity-photo`, `complete` rejected with **`400`** | Display completed badge, completion timestamp, photos, and remarks; disable edit/upload buttons. |
| `Unable to Complete` | Employee reported an operational exception via `/api/report-activity-issue` | • Read-only from mobile execution flow (`start`, `upload-activity-photo`, `complete` rejected with **`400`**)<br>• Admin resolution in web portal resets status back to `Pending` | Show exception status; lock execution until Admin resolves issue and resets task to `Pending`. |
| `Exception Reported` | Operational exception state (defined in `STATUS_CHOICES`; not currently written by mobile APIs) | • `start`, `upload-activity-photo`, `complete` rejected with **`400`** | Treat as locked/read-only exception state; contact supervisor/admin. |
| `Under Review` | Admin set associated issue to `Under Review` | • `start`, `upload-activity-photo`, `complete` rejected with **`400`** | Display "Under Admin Review" badge; lock execution/completion. |
| `Rejected` | Model label: `Rejected / Resubmission Required` | • **Important:** In current backend code, `start`, `upload-activity-photo`, and `complete` reject `Rejected` with **`400`**, and no mobile/admin transition moves `Rejected` back to `Pending` or `In Progress`. | Display status badge; do not allow photo upload or completion unless backend adds a reset/resubmit flow. |

### Status Transition Diagram

```mermaid
stateDiagram-v2
    [*] --> Pending : Scheduled occurrence created

    Pending --> InProgress : POST /api/start-activity-instance\nOR POST /api/upload-activity-photo (Before)
    InProgress --> InProgress : POST /api/upload-activity-photo\n(Before / Intermediate / After)

    Pending --> Completed : POST /api/complete-activity-instance\n(only when no photos required)
    InProgress --> Completed : POST /api/complete-activity-instance\n(required Before/After validated)

    Pending --> UnableToComplete : POST /api/report-activity-issue
    InProgress --> UnableToComplete : POST /api/report-activity-issue

    UnableToComplete --> UnderReview : Admin sets Issue = Under Review
    UnableToComplete --> Pending : Admin resolves Issue (Resolved)
    UnderReview --> Pending : Admin resolves Issue (Resolved)

    Completed --> [*]
```

---

## 4. Authentication & Security Documentation

### 4.1 How `/api/login` Works (Verified Code Behavior)
Inspecting `login` in `apps/api/views.py` (lines 126–184):
1. Validates `username` (`Employee.app_username`) and `password` (`Employee.app_password` checked via `LaravelBcryptPasswordHasher` or Django `check_password`).
2. Checks `employee.status == 'active'` (returns `403` if inactive).
3. Updates `employee.fcm_token` if supplied.
4. Returns JSON containing employee profile fields including `data.id` (`Employee.id`).
5. **No Django session is created:** `/api/login` does **not** write to `request.session`. (Only the web portal `/admin/login` sets `request.session['user_id']` and `request.session['is_admin']`.)
6. **No token is issued:** `/api/login` does **not** generate or return a JWT, DRF Token, OAuth token, or API key.
7. **Cookies:** Stateless mobile requests do **not** receive or require cookies. All endpoints in `apps/api/views.py` are decorated with `@csrf_exempt`.

### 4.2 How Subsequent Activity Requests Authenticate (`_resolve_employee_auth`)
- **If a non-admin web/cookie session exists** (`request.session.get('user_id')` and `is_admin != 1`):
  - The session `user_id` is used as the trusted identity.
  - Any `emp_id` or `employee_id` supplied in the request body or query string is validated against `session['user_id']`; a mismatch returns **HTTP `403`**.
- **If no employee session exists (standard stateless mobile app flow):**
  - The backend reads `emp_id` or `employee_id` from JSON body, `POST` form fields, or `GET` query params.
  - If both `emp_id` and `employee_id` are sent with different values, it returns **HTTP `403`**.
  - It checks that the `Employee` record exists and has `status == 'active'`.

### 4.3 Critical Security Limitation — Do Not Treat `emp_id` as Secure Authentication

> **SECURITY WARNING:** In stateless mobile mode (which `/api/login` currently forces because it returns neither a session cookie nor a bearer token), **the backend trusts a client-supplied integer `emp_id` / `employee_id` as the caller's identity**.  
> - Any unauthenticated client that sends another employee's integer ID (e.g., `emp_id=5`) can impersonate Employee 5 on all endpoints.  
> - **What IS enforced:** Once identified as Employee A, `check_activity_access` strictly blocks Employee A from modifying activities assigned to Employee B (`403`), and session-cookie callers cannot spoof another `emp_id`.  
> - **Unprotected endpoints:** `get_activity_form_schema` and `report_activity_issue` only call `authenticate_employee_request` (active employee check) and do **not** call `check_activity_access`, meaning an active employee could read another activity's schema or report an issue against an instance not assigned to them.

### 4.4 Object-Level Authorization Matrix (`check_activity_access`)

| Caller Role vs. `ProjectActivityInstance` | `start` | `upload-photo` | `submit-form` | `complete` | `get-detail` |
|---|---|---|---|---|---|
| Assigned employee (`inst.assigned_employee_id == emp.id`) | Allowed | Allowed | Allowed | Allowed | Allowed |
| Other `field_staff` when assigned to someone else | **403** | **403** | **403** | **403** | Allowed (read-only) |
| `site_manager` when assigned to someone else | **403** | **403** | **403** | **403** | Allowed (read-only) |
| Project `site_manager` or `field_staff` when `assigned_employee` is `null` | Allowed (claims task) | Allowed | Allowed | Allowed | Allowed |
| Non-project employee (neither assigned nor in project team) | **403** | **403** | **403** | **403** | **403** |
| Session-authenticated user sending mismatched `emp_id` | **403** | **403** | **403** | **403** | **400** *(returns error string)* |

### 4.5 Recommended Minimal Authentication Hardening (Backend Recommendation Only)
To secure stateless mobile API calls with minimal impact on existing mobile contracts:
1. Generate a cryptographic token on `/api/login` (e.g., store a random `api_token` / DRF `Token` or HMAC-signed token tied to `Employee`) and return `"token": "..."` in `login` response `data`.
2. Require `Authorization: Bearer <token>` in `_resolve_employee_auth`, resolve the employee exclusively from the verified token, and keep `emp_id`/`employee_id` validation only as a cross-check (returning `403` on mismatch, `401` on missing/invalid token).
3. Apply `check_activity_access` to `get_activity_form_schema` and `report_activity_issue` as well.

---

## 5. Photo Requirement Precedence Rules

Verified directly from `get_activity_photo_requirements(inst)` in `apps/api/views.py` (lines 1966–2006) during `POST /api/complete-activity-instance`:

```
1. Active ActivityFormConfiguration (activity = inst.activity, is_active = True)
   └── Has ActivityFormPhotoSetting (`photo_settings`)?
       ├── YES & enable_photo_capture == False ──► No photos required (ignores stale required flags)
       └── YES & enable_photo_capture == True  ──► Enforce before_photo_required / after_photo_required (min 1 each if True)

2. Else: Attached DynamicForm (`inst.project_activity.form.form_schema['photo_settings']`)
   └── Non-empty dict `photo_settings` present?
       ├── YES & enable_photo_capture == False ──► No photos required
       └── YES & enable_photo_capture == True  ──► Enforce before_photo_required / after_photo_required (min 1 each if True)

3. Else (Legacy Fallback): `inst.activity.photo_required`
   ├── True  ──► Require BOTH Before (>= 1) AND After (>= 1)
   └── False ──► No photos required
```

> **Note:** Neither `ActivityFormPhotoSetting` nor `ActivityFormService.build_dynamic_form_schema` defines `min_before_photos` or `min_after_photos` columns/keys; whenever a stage is required, the minimum required count is `1`.

---

## 6. Endpoint Reference

### 6.1 Employee Login
- **API Name:** Login API
- **Full URL:** `<BASE_URL>/api/login`
- **HTTP Method:** `POST`
- **Purpose:** Authenticates mobile employee credentials, updates FCM push token, and returns `employee.id` and profile data.
- **Authentication:** None (public endpoint)
- **Required Headers:** `Content-Type: application/json` (or `multipart/form-data` / `application/x-www-form-urlencoded`)
- **Requires Authenticated Employee Session:** No (and does **not** create one)

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `username` | string | Yes | Employee `app_username` | `"rahul.sharma"` |
| `password` | string | Yes | Plaintext password verified against bcrypt/Django hash | `"secret123"` |
| `fcm_token` | string | No | Firebase Cloud Messaging device token (updates `Employee.fcm_token` if non-empty) | `"dX9k..."` |

#### Successful Response (`200 OK`)
```json
{
  "success": true,
  "message": "Login successful.",
  "data": {
    "id": 12,
    "company_id": 1,
    "name": "Rahul Sharma",
    "role": 3,
    "app_username": "rahul.sharma",
    "email": "rahul@solarpro.local",
    "phone": "9876543210",
    "status": "active",
    "fcm_token": "dX9k..."
  }
}
```
- `data.id` (`integer`): Employee ID used in subsequent mobile API calls as `emp_id` / `employee_id`.
- `data.role` (`integer | null`): Maps to `DesignationMaster.id`.

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `401` | Invalid username or password | `{"success": false, "message": "Invalid username or password."}` |
| `403` | Employee `status != "active"` | `{"success": false, "message": "Your account is inactive. Please contact the administrator."}` |
| `405` | HTTP method is not `POST` | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing `username` or `password` | `{"success": false, "message": "Validation failed. Username and password are required.", "errors": {"username": ["The username field is required."], "password": []}}` |
| `500` | Unhandled server error | `{"success": false, "message": "An error occurred during login.", "error": "..."}` |

---

### 6.2 Get Projects by Employee ID
- **API Name:** Projects by Employee ID
- **Full URL:** `<BASE_URL>/api/get-project-by-employee-id`
- **HTTP Method:** `POST`
- **Purpose:** Retrieves projects assigned to the employee (as `site_manager` or in `field_staff`) along with project documents.
- **Authentication:** `employee_id` in request payload (no session/token check)
- **Content-Type:** `application/json` or `application/x-www-form-urlencoded`
- **Requires Authenticated Employee Session:** No

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `employee_id` | integer | Yes | Employee ID *(note: only `employee_id` is read here, not `emp_id`)* | `12` |

#### Successful Response (`200 OK`)
```json
{
  "success": true,
  "message": "Projects retrieved successfully.",
  "data": [
    {
      "id": 4,
      "company_id": 1,
      "client_name": "Shree Solar Test 1",
      "site_id": 2,
      "site_manager": 5,
      "field_staff": [12, 14],
      "status": "in_progress",
      "start_date": "2026-01-01",
      "end_date": "2026-12-31",
      "reporting_frequency": "Weekly",
      "notes": "Phase 1 array",
      "documents": [
        {
          "project_document_id": 9,
          "document_path": "project_docs/layout.pdf",
          "document_type_id": 1,
          "document_name": "Site Layout",
          "name": "layout.pdf"
        }
      ]
    }
  ]
}
```

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `404` | Employee not found, or no projects assigned | `{"success": false, "message": "No project assigned."}` |
| `405` | Non-`POST` request | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing `employee_id` | `{"success": false, "message": "Validation failed. Employee ID is required.", "errors": {"employee_id": ["Employee ID is required."]}}` |
| `500` | Unhandled server error | `{"success": false, "message": "An error occurred while retrieving projects.", "error": "..."}` |

---

### 6.3 Get Employee Activities
- **API Name:** Get Employee Activities
- **Full URL:** `<BASE_URL>/api/get-employee-activities`
- **HTTP Method:** `GET` (also accepts `POST`; method is not restricted)
- **Purpose:** Lists activity occurrences assigned to the employee (or unassigned occurrences on projects where the employee is `site_manager` or `field_staff`).
- **Authentication:** `_resolve_employee_auth` (cookie session if non-admin session active, else `emp_id` or `employee_id`)
- **Content-Type:** Query parameters (`GET`) or `application/json` / form-data (`POST`)
- **Requires Authenticated Employee Session:** No (supports stateless `emp_id`/`employee_id` or cookie session)

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no cookie session) | Employee ID. Must match session if cookie session is active. | `12` |
| `project_id` | integer | No | Filter instances by project ID (ignored if non-numeric) | `4` |
| `status` | string | No | Filter by exact instance status (`Pending`, `In Progress`, `Completed`, etc.) | `"Pending"` |
| `date` | string (`YYYY-MM-DD`) | No | Filter by `scheduled_date` | `"2026-11-30"` |

#### Successful Response (`200 OK`)
```json
{
  "success": true,
  "message": "Assigned activities retrieved successfully.",
  "employee_id": 12,
  "count": 1,
  "data": [
    {
      "id": 105,
      "project_id": 4,
      "project_name": "Solar Test 1 Plant",
      "client_name": "Shree Solar Test 1",
      "activity_id": 2,
      "activity_title": "Solar Panel Cleaning",
      "activity_category": "Cleaning",
      "scheduled_date": "2026-11-30",
      "due_date": "2026-11-30",
      "frequency": "Daily",
      "status": "Pending",
      "estimated_duration": "2 hrs",
      "photo_required": true,
      "photos_uploaded": 0,
      "has_issues": false,
      "form_id": 7,
      "form_name": "Daily Check List Final",
      "actual_start_time": null,
      "actual_completion_time": null
    }
  ]
}
```
- `data[].id`: The `instance_id` used in all subsequent endpoints.
- `data[].photo_required`: Reflects `ActivityMaster.photo_required` (boolean). Use `/api/get-activity-instance-detail` for granular Before/After `photo_rules` from `ActivityFormConfiguration`.

#### Error Responses
| HTTP Status | Condition | Notes / Example |
|---|---|---|
| `400` | Missing/invalid/unregistered `emp_id`, or session mismatch | `{"success": false, "message": "Employee ID is required."}` *(Note: session mismatch returns `400` here because this unchanged view maps `err` without `'inactive'` to `400`)* |
| `401` | Employee account is inactive (`'inactive' in err`) | `{"success": false, "message": "Employee account is inactive."}` |
| `500` | Invalid `date` format or unexpected error | `{"success": false, "message": "Error retrieving employee activities.", "error": "..."}` |

---

### 6.4 Get Activity Instance Detail
- **API Name:** Get Activity Instance Detail
- **Full URL:** `<BASE_URL>/api/get-activity-instance-detail`
- **HTTP Method:** `GET` (also accepts `POST`; method is not restricted)
- **Purpose:** Fetches complete details for a single `ProjectActivityInstance`, including uploaded photos, reported issues, form submission data, and `ActivityFormPhotoSetting` rules.
- **Authentication:** `authenticate_employee_request` + project/assignment read check (`assigned_employee`, `site_manager`, or `field_staff`)
- **Requires Authenticated Employee Session:** No (supports stateless `emp_id`/`employee_id` or cookie session)

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no cookie session) | Employee ID | `12` |
| `instance_id` | integer | Yes | Target `ProjectActivityInstance.id` | `105` |

#### Successful Response (`200 OK`)
```json
{
  "success": true,
  "message": "Activity instance details retrieved successfully.",
  "data": {
    "id": 105,
    "project_id": 4,
    "project_name": "Solar Test 1 Plant",
    "client_name": "Shree Solar Test 1",
    "activity_id": 2,
    "activity_title": "Solar Panel Cleaning",
    "activity_category": "Cleaning",
    "description": "Routine dry/wet panel cleaning",
    "scheduled_date": "2026-11-30",
    "due_date": "2026-11-30",
    "frequency": "Daily",
    "status": "In Progress",
    "assigned_employee_id": 12,
    "assigned_employee_name": "Rahul Sharma",
    "form_id": 7,
    "form_name": "Daily Check List Final",
    "photo_rules": {
      "enable_photo_capture": true,
      "before_photo_required": true,
      "after_photo_required": true,
      "optional_photo": false,
      "photo_instructions": "Capture clear before and after photos.",
      "gps_required": true
    },
    "photos": [
      {
        "id": 456,
        "stage": "Before",
        "file_url": "/media/activity_photos/act_105_before_a1b2c3d4e5.jpg",
        "latitude": 18.5204,
        "longitude": 73.8567,
        "capture_timestamp": "2026-11-30T10:15:00+05:30",
        "created_at": "2026-11-30T10:15:05+05:30"
      }
    ],
    "issues": [],
    "submission_data": {},
    "validation_result": {},
    "completion_remarks": null,
    "actual_start_time": "2026-11-30T10:15:05+05:30",
    "actual_completion_time": null
  }
}
```
- Note: `photo_rules` is `{}` if no `ActivityFormConfiguration` with `photo_settings` exists for `inst.activity` (even if `form_schema['photo_settings']` or `ActivityMaster.photo_required` is set). See [Section 8](#8-verified-inconsistencies--backend-gaps).

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Auth failure (missing/inactive/unregistered employee) | `{"success": false, "message": "Employee ID is required."}` |
| `403` | Employee is neither `assigned_employee` nor project `site_manager` / `field_staff` | `{"success": false, "message": "You are not authorized to view this activity."}` |
| `404` | `ProjectActivityInstance` not found | `{"success": false, "message": "Activity instance not found."}` |
| `422` | Missing `instance_id` | `{"success": false, "message": "instance_id is required."}` |
| `500` | Non-numeric `instance_id` or unexpected error | `{"success": false, "message": "Error retrieving activity instance details.", "error": "..."}` |

---

### 6.5 Get Activity Form Schema
- **API Name:** Get Activity Form Schema
- **Full URL:** `<BASE_URL>/api/get-activity-form-schema`
- **HTTP Method:** `GET` (also accepts `POST`; method is not restricted)
- **Purpose:** Fetches the `DynamicForm.form_schema` and `ActivityFormService` `builder_fields` for rendering checklist questions on mobile.
- **Authentication:** `authenticate_employee_request` *(does **not** check `check_activity_access`)*
- **Requires Authenticated Employee Session:** No

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no cookie session) | Employee ID | `12` |
| `instance_id` | integer | Conditional (provide `instance_id` or `form_id`) | Resolves attached `ProjectActivity.form` and `ActivityMaster` | `105` |
| `form_id` | integer | Conditional (fallback if `instance_id` omitted or has no attached form) | Direct `DynamicForm.id` | `7` |

#### Successful Response (`200 OK`)
```json
{
  "success": true,
  "message": "Form configuration schema retrieved.",
  "form": {
    "id": 7,
    "form_name": "Daily Check List Final",
    "description": "Routine solar inspection",
    "form_schema": {
      "form_type": "activity_form",
      "version": "2.0",
      "photo_settings": {
        "enable_photo_capture": true,
        "before_photo_required": true,
        "after_photo_required": true
      },
      "sections": []
    },
    "builder_fields": []
  }
}
```

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Missing/invalid/inactive employee | `{"success": false, "message": "Employee ID is required."}` |
| `404` | No form attached to instance and `form_id` not found | `{"success": false, "message": "No form attached or form not found."}` |
| `500` | Unexpected error | `{"success": false, "message": "Error fetching activity form schema.", "error": "..."}` |

*(403 and 422 are not implemented on this endpoint.)*

---

### 6.6 Start Activity Instance
- **API Name:** Start Activity Instance *(Modified)*
- **Full URL:** `<BASE_URL>/api/start-activity-instance`
- **HTTP Method:** `POST`
- **Purpose:** Transitions a `Pending` activity to `In Progress`, sets `actual_start_time` (if unset), and claims `assigned_employee` if the instance was unassigned.
- **Authentication:** `authenticate_activity_employee` + `check_activity_access`
- **Content-Type:** `application/json` or `application/x-www-form-urlencoded` / `multipart/form-data`
- **Requires Authenticated Employee Session:** No (supports stateless `emp_id`/`employee_id` or cookie session; enforces session match if cookie present)

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no cookie session) | Employee ID | `12` |
| `instance_id` | integer | Yes | Target `ProjectActivityInstance.id` | `105` |

#### Successful Response (`200 OK`)
```json
{
  "success": true,
  "message": "Activity started successfully.",
  "instance_id": 105,
  "status": "In Progress",
  "actual_start_time": "2026-11-30T10:14:00+05:30"
}
```
- Note: Calling `start-activity-instance` when already `In Progress` succeeds (`200`) and preserves the original `actual_start_time`.

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Auth error (missing/inactive/invalid employee), OR activity already `Completed` / terminal (`Unable to Complete`, `Exception Reported`, `Under Review`, `Rejected`) | `{"status": false, "success": false, "error": "Cannot start activity while in 'Unable to Complete' status.", "message": "Cannot start activity while in 'Unable to Complete' status."}` |
| `403` | Employee lacks object-level access (`check_activity_access`) or mismatched session/`emp_id` | `{"status": false, "success": false, "error": "You are not authorized to perform actions on this activity.", "message": "You are not authorized to perform actions on this activity."}` |
| `404` | Instance not found | `{"success": false, "message": "Activity instance not found."}` |
| `405` | Non-`POST` method | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing or non-integer `instance_id` | `{"status": false, "success": false, "error": "instance_id is required.", "message": "instance_id is required."}` |
| `500` | Unexpected error | `{"success": false, "message": "Error starting activity.", "error": "..."}` |

---

### 6.7 Upload Activity Photo
- **API Name:** Upload Activity Photo *(Modified)*
- **Full URL:** `<BASE_URL>/api/upload-activity-photo`
- **HTTP Method:** `POST`
- **Purpose:** Uploads Before, Intermediate, or After photo evidence with optional GPS and capture timestamp; transitions `Pending` → `In Progress` exclusively on `Before` uploads.
- **Authentication:** `authenticate_activity_employee` + `check_activity_access`
- **Content-Type:** **`multipart/form-data`** *(required because `request.POST` and `request.FILES` are read directly; do not send JSON)*
- **Requires Authenticated Employee Session:** No (supports stateless `emp_id`/`employee_id` or cookie session; enforces session match if cookie present)

#### Request Parameters (Multipart Form Fields)
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer (string in multipart) | Conditional (Yes if no cookie session) | Employee ID | `"12"` |
| `instance_id` | integer (string in multipart) | Yes | Target `ProjectActivityInstance.id` | `"105"` |
| `photo_stage` | string | Yes | Allowed values (case-insensitive, trimmed): `"Before"`, `"After"`, `"Intermediate"`. Missing or unsupported values return `422`. | `"Before"` |
| `photo` | file (binary) | Yes | Image file (`request.FILES['photo']`). Stored under `media/activity_photos/act_<id>_<stage>_<uuid>.<ext>`. | `@before.jpg` |
| `latitude` | decimal string | No | GPS latitude (`Decimal(11, 8)`). Invalid numeric strings return `422`. | `"18.5204"` |
| `longitude` | decimal string | No | GPS longitude (`Decimal(11, 8)`). Invalid numeric strings return `422`. | `"73.8567"` |
| `capture_timestamp` | ISO-8601 string | No | Capture time (`2026-11-30T10:15:00Z` or offset). Defaults to server `timezone.now()` if omitted or unparseable. | `"2026-11-30T10:15:00+05:30"` |

#### Successful Response (`201 Created`)
```json
{
  "status": true,
  "success": true,
  "message": "Before photo uploaded successfully.",
  "instance_id": 105,
  "activity_status": "In Progress",
  "photo": {
    "id": 456,
    "stage": "Before",
    "photo_stage": "Before",
    "file_url": "/media/activity_photos/act_105_before_a1b2c3d4e5.jpg",
    "capture_timestamp": "2026-11-30T10:15:00+05:30",
    "latitude": 18.5204,
    "longitude": 73.8567,
    "created_at": "2026-11-30T10:15:05.123456+05:30"
  }
}
```
- `status` (`boolean`): Always `true` on `201` success (preserved/requested flag; **activity status is in `activity_status`**).
- `instance_id` (`integer`): Persisted `ProjectActivityInstance.id`.
- `activity_status` (`string`): Actual persisted `inst.status` after upload (`"In Progress"` after `Before` or `After`/`Intermediate` on an in-progress task).
- `photo.stage` & `photo.photo_stage`: Both contain the normalized stage (`"Before"`, `"After"`, `"Intermediate"`).
- `photo.file_url`: Relative media path (`/media/...`); prepend `<BASE_URL>` when rendering.

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Auth failure (missing/inactive/invalid employee), OR activity in terminal/exception status (`Completed`, `Unable to Complete`, `Exception Reported`, `Under Review`, `Rejected`) | `{"status": false, "success": false, "error": "Cannot upload After photo when activity is in 'Completed' status.", "message": "..."}` |
| `403` | Employee not authorized for this instance, or session/`emp_id` mismatch | `{"status": false, "success": false, "error": "You are not authorized to perform actions on this activity.", "message": "..."}` |
| `404` | Instance not found | `{"success": false, "message": "Activity instance not found."}` |
| `405` | Non-`POST` method | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing/invalid `instance_id`, missing `photo`, missing/unsupported `photo_stage`, invalid `latitude`/`longitude`, or `After`/`Intermediate` uploaded before a `Before` photo exists | `{"status": false, "success": false, "error": "Before photo must be uploaded before uploading After photo.", "message": "Before photo must be uploaded before uploading After photo."}` |
| `500` | Disk/DB write error (newly written file is automatically deleted on rollback) | `{"success": false, "message": "Error uploading activity photo.", "error": "..."}` |

---

### 6.8 Submit Activity Form
- **API Name:** Submit Activity Form *(Modified)*
- **Full URL:** `<BASE_URL>/api/submit-activity-form`
- **HTTP Method:** `POST`
- **Purpose:** Saves checklist answers into `FormSubmission` (if a `DynamicForm` is attached), evaluates matrix flag rules and `ActivityFormService` business rules, and updates `inst.submission_data` & `inst.validation_result`.
- **Authentication:** `authenticate_activity_employee` + `check_activity_access`
- **Content-Type:** `application/json` (recommended so `submission_data` is parsed as a JSON object; multipart/form-urlencoded is accepted by `get_request_data`, though `submission_data` would be a string and `inst.submission_data` defaults to `{}` if not a `dict`)
- **Requires Authenticated Employee Session:** No

#### Request Parameters (`application/json`)
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no cookie session) | Employee ID | `12` |
| `instance_id` | integer | Yes | Target `ProjectActivityInstance.id` | `105` |
| `submission_data` | object (`dict`) | Yes | Checklist answers. Matrix forms use `{"sections": [{"name": "...", "rows": [{"id": "...", "name": "...", "answers": {"Block 01": "OK"}}]}]}`; builder forms map field IDs/labels. | `{"sections": [...]}` |

#### Successful Response (`200 OK`)
```json
{
  "success": true,
  "message": "Form answers submitted and saved successfully.",
  "submission_id": 88,
  "validation_result": {
    "status": "valid",
    "exceptions": []
  }
}
```
- `submission_id`: Created `FormSubmission.id`, or `null` if no `DynamicForm` is attached to `ProjectActivity`.
- `validation_result.status`: `"valid"`, `"exception"`, or `"error"` (when `ActivityFormConfiguration` exists).

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Auth failure (missing/inactive/invalid employee) | `{"status": false, "success": false, "error": "Employee ID is required.", "message": "Employee ID is required."}` |
| `403` | Unauthorized employee or session/`emp_id` spoofing | `{"status": false, "success": false, "error": "You are not authorized to perform actions on this activity.", "message": "..."}` |
| `404` | Instance not found | `{"success": false, "message": "Activity instance not found."}` |
| `405` | Non-`POST` method | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing/invalid `instance_id` or `submission_data is None` | `{"success": false, "message": "instance_id and submission_data are required."}` |
| `500` | Unexpected error | `{"success": false, "message": "Error submitting activity form answers.", "error": "..."}` |

---

### 6.9 Complete Activity Instance
- **API Name:** Complete Activity Instance *(Modified)*
- **Full URL:** `<BASE_URL>/api/complete-activity-instance`
- **HTTP Method:** `POST`
- **Purpose:** Validates terminal-state guards and authoritative Before/After photo requirements, then marks the activity `Completed`.
- **Authentication:** `authenticate_activity_employee` + `check_activity_access`
- **Content-Type:** `application/json` or `application/x-www-form-urlencoded` / `multipart/form-data`
- **Requires Authenticated Employee Session:** No

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no cookie session) | Employee ID | `12` |
| `instance_id` | integer | Yes | Target `ProjectActivityInstance.id` | `105` |
| `remarks` | string | No | Optional completion remarks (trimmed; stored only if non-empty) | `"All panels cleaned and verified."` |

#### Successful Response (`200 OK`)
```json
{
  "success": true,
  "message": "Activity marked as completed successfully.",
  "instance_id": 105,
  "status": "Completed",
  "completed_at": "2026-11-30T11:02:18.450120+05:30"
}
```

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Auth failure, OR already `Completed`, OR in `Unable to Complete` / `Exception Reported` / `Under Review` / `Rejected` | `{"status": false, "success": false, "error": "Activity is already completed.", "message": "Activity is already completed."}` |
| `403` | Unauthorized employee or session/`emp_id` spoofing | `{"status": false, "success": false, "error": "You are not authorized to perform actions on this activity.", "message": "..."}` |
| `404` | Instance not found | `{"success": false, "message": "Activity instance not found."}` |
| `405` | Non-`POST` method | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing/invalid `instance_id`, OR missing required Before photo, OR missing required After photo | `{"status": false, "success": false, "error": "Mandatory After Photo is required before completing this activity (captured: 0, required: 1).", "message": "..."}` |
| `500` | Unexpected error | `{"success": false, "message": "Error completing activity instance.", "error": "..."}` |

---

### 6.10 Report Activity Issue
- **API Name:** Report Activity Issue
- **Full URL:** `<BASE_URL>/api/report-activity-issue`
- **HTTP Method:** `POST`
- **Purpose:** Reports an operational exception when an employee cannot complete an activity; creates `ProjectActivityIssue` and updates `inst.status` to `"Unable to Complete"`.
- **Authentication:** `authenticate_employee_request` *(note: does **not** check `check_activity_access`)*
- **Content-Type:** `multipart/form-data` (if uploading `supporting_photo`) or `application/json`
- **Requires Authenticated Employee Session:** No

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no cookie session) | Employee ID | `12` |
| `instance_id` | integer | Yes | Target `ProjectActivityInstance.id` | `105` |
| `issue_category` | string | Yes | Recommended choices in `ProjectActivityIssue.ISSUE_CATEGORY_CHOICES`: `Equipment Not Working`, `Material Unavailable`, `Site Inaccessible`, `No Manpower Available`, `Weather Conditions`, `Safety Issue`, `Technical Problem`, `Other Operational Reason` | `"Site Inaccessible"` |
| `short_description` | string | Yes | Brief issue summary | `"Inverter room locked"` |
| `detailed_explanation` | string | Yes | Full explanation of the blocker | `"Security key unavailable at site."` |
| `latitude` | decimal string | No | GPS latitude | `"18.5204"` |
| `longitude` | decimal string | No | GPS longitude | `"73.8567"` |
| `supporting_photo` | file (binary) | No | Optional photo (`request.FILES['supporting_photo']`), saved to `media/activity_issues/` | `@locked.jpg` |

#### Successful Response (`201 Created`)
```json
{
  "success": true,
  "message": "Inability to complete activity reported successfully. Your report is under review.",
  "issue_id": 19,
  "status": "Unable to Complete"
}
```

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Auth failure (missing/inactive/invalid employee) | `{"success": false, "message": "Employee ID is required."}` |
| `404` | Instance not found | `{"success": false, "message": "Activity instance not found."}` |
| `405` | Non-`POST` method | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing required fields (`instance_id`, `issue_category`, `short_description`, `detailed_explanation`) | `{"success": false, "message": "Validation failed.", "errors": {"instance_id": [], "issue_category": ["Issue category is required."], "short_description": [], "detailed_explanation": []}}` |
| `500` | Non-numeric `instance_id` or unexpected error | `{"success": false, "message": "Error reporting activity exception.", "error": "..."}` |

---

### 6.11 Get Employee Activity History
- **API Name:** Get Employee Activity History
- **Full URL:** `<BASE_URL>/api/get-employee-activity-history`
- **HTTP Method:** `GET` (also accepts `POST`; method is not restricted)
- **Purpose:** Returns combined history of activities completed (`submitted_by=employee`) and issues reported (`reported_by=employee`) by the employee.
- **Authentication:** `authenticate_employee_request`
- **Requires Authenticated Employee Session:** No

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no cookie session) | Employee ID | `12` |

#### Successful Response (`200 OK`)
```json
{
  "success": true,
  "message": "Activity history retrieved successfully.",
  "employee_id": 12,
  "data": [
    {
      "type": "execution",
      "instance_id": 105,
      "activity_title": "Solar Panel Cleaning",
      "project_name": "Solar Test 1 Plant",
      "scheduled_date": "2026-11-30",
      "completed_at": "2026-11-30T11:02:18.450120+05:30",
      "status": "Completed",
      "remarks": "All panels cleaned and verified."
    },
    {
      "type": "issue",
      "issue_id": 19,
      "instance_id": 106,
      "activity_title": "Inverter Check",
      "project_name": "Solar Test 1 Plant",
      "issue_category": "Site Inaccessible",
      "short_description": "Inverter room locked",
      "reported_at": "2026-11-30T09:40:00+05:30",
      "issue_status": "Reported",
      "admin_remarks": null
    }
  ]
}
```

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Auth failure (missing/inactive/invalid employee) | `{"success": false, "message": "Employee ID is required."}` |
| `500` | Unexpected error | `{"success": false, "message": "Error retrieving activity history.", "error": "..."}` |

---

### 6.12 Standalone Dynamic Form APIs
In `apps/api/urls.py`, `/api/get-dynamic-forms`, `/api/submit-form`, and `/api/get-employee-submissions/<int:emp_id>` handle standalone project checklists (`DynamicForm` / `FormSubmission`) outside `ProjectActivityInstance`.  
For the Project Activity workflow, use **`/api/get-activity-form-schema`** and **`/api/submit-activity-form`** instead.

---

## 7. Developer Integration Examples

### 7.1 cURL Examples

#### Login
```bash
curl -X POST "http://127.0.0.1:8000/api/login" \
  -H "Content-Type: application/json" \
  -d '{
    "username": "rahul.sharma",
    "password": "your_password",
    "fcm_token": "device_fcm_token_here"
  }'
```

#### Fetch Employee Activities
```bash
curl -X GET "http://127.0.0.1:8000/api/get-employee-activities?emp_id=12&status=Pending"
```

#### Fetch Activity Instance Detail
```bash
curl -X GET "http://127.0.0.1:8000/api/get-activity-instance-detail?emp_id=12&instance_id=105"
```

#### Start Activity Instance
```bash
curl -X POST "http://127.0.0.1:8000/api/start-activity-instance" \
  -H "Content-Type: application/json" \
  -d '{
    "emp_id": 12,
    "instance_id": 105
  }'
```

#### Upload Before Photo (Multipart)
```bash
curl -X POST "http://127.0.0.1:8000/api/upload-activity-photo" \
  -F "emp_id=12" \
  -F "instance_id=105" \
  -F "photo_stage=Before" \
  -F "latitude=18.5204" \
  -F "longitude=73.8567" \
  -F "capture_timestamp=2026-11-30T10:15:00+05:30" \
  -F "photo=@/path/to/before_photo.jpg"
```

#### Upload After Photo (Multipart)
```bash
curl -X POST "http://127.0.0.1:8000/api/upload-activity-photo" \
  -F "emp_id=12" \
  -F "instance_id=105" \
  -F "photo_stage=After" \
  -F "latitude=18.5204" \
  -F "longitude=73.8567" \
  -F "capture_timestamp=2026-11-30T10:55:00+05:30" \
  -F "photo=@/path/to/after_photo.jpg"
```

#### Submit Activity Form
```bash
curl -X POST "http://127.0.0.1:8000/api/submit-activity-form" \
  -H "Content-Type: application/json" \
  -d '{
    "emp_id": 12,
    "instance_id": 105,
    "submission_data": {
      "sections": [
        {
          "name": "PV Block",
          "rows": [
            {
              "id": "cp_1",
              "name": "Modules Cleaned",
              "answers": { "Block 01": "OK", "Remark": "Done" }
            }
          ]
        }
      ]
    }
  }'
```

#### Complete Activity Instance
```bash
curl -X POST "http://127.0.0.1:8000/api/complete-activity-instance" \
  -H "Content-Type: application/json" \
  -d '{
    "emp_id": 12,
    "instance_id": 105,
    "remarks": "Cleaning completed across all blocks."
  }'
```

#### Complete Activity Failure Example (`422 Unprocessable Entity`)
```json
{
  "status": false,
  "success": false,
  "error": "Mandatory After Photo is required before completing this activity (captured: 0, required: 1).",
  "message": "Mandatory After Photo is required before completing this activity (captured: 0, required: 1)."
}
```

---

### 7.2 Optional Illustrative Mobile Client Example (React Native `fetch`)

> **Note:** The framework used by your mobile app was not specified in the backend repository. The React Native `fetch` snippets below are **optional and illustrative**, matching the verified backend endpoints and payload schemas.

```javascript
const BASE_URL = 'http://127.0.0.1:8000/api';

// 1. Fetch assigned activities
export async function fetchEmployeeActivities(empId, filters = {}) {
  const params = new URLSearchParams({ emp_id: String(empId), ...filters });
  const res = await fetch(`${BASE_URL}/get-employee-activities?${params.toString()}`);
  const json = await res.json();
  if (!res.ok) throw new Error(json.message || 'Failed to fetch activities');
  return json.data;
}

// 2. Fetch activity instance details
export async function fetchActivityDetail(empId, instanceId) {
  const params = new URLSearchParams({
    emp_id: String(empId),
    instance_id: String(instanceId),
  });
  const res = await fetch(`${BASE_URL}/get-activity-instance-detail?${params.toString()}`);
  const json = await res.json();
  if (!res.ok) throw new Error(json.message || 'Failed to fetch activity detail');
  return json.data;
}

// 3. Upload Before or After photo (multipart/form-data)
export async function uploadActivityPhoto({
  empId,
  instanceId,
  photoStage, // 'Before' | 'Intermediate' | 'After'
  fileUri,
  fileName = 'photo.jpg',
  mimeType = 'image/jpeg',
  latitude,
  longitude,
  captureTimestamp,
}) {
  const formData = new FormData();
  formData.append('emp_id', String(empId));
  formData.append('instance_id', String(instanceId));
  formData.append('photo_stage', photoStage);
  formData.append('photo', {
    uri: fileUri,
    name: fileName,
    type: mimeType,
  });

  if (latitude != null) formData.append('latitude', String(latitude));
  if (longitude != null) formData.append('longitude', String(longitude));
  if (captureTimestamp) formData.append('capture_timestamp', captureTimestamp);

  // Do NOT manually set Content-Type for multipart/form-data in fetch; RN sets the boundary.
  const res = await fetch(`${BASE_URL}/upload-activity-photo`, {
    method: 'POST',
    body: formData,
  });
  const json = await res.json();
  if (!res.ok) {
    throw new Error(json.error || json.message || `Photo upload failed (${res.status})`);
  }
  // json.activity_status holds the persisted ProjectActivityInstance.status
  return json;
}

// 4. Complete activity instance
export async function completeActivity(empId, instanceId, remarks = '') {
  const res = await fetch(`${BASE_URL}/complete-activity-instance`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      emp_id: empId,
      instance_id: instanceId,
      remarks,
    }),
  });
  const json = await res.json();
  if (!res.ok) {
    throw new Error(json.error || json.message || `Completion failed (${res.status})`);
  }
  return json;
}
```

---

## 8. Verified Inconsistencies & Backend Gaps

1. **Response key variance across endpoints (`status` vs `success`):**
   - `upload_activity_photo` (`201`) returns `"status": true` (boolean) and `"activity_status": "In Progress"`.
   - `start_activity_instance` (`200`), `complete_activity_instance` (`200`), and `report_activity_issue` (`201`) return `"success": true` and `"status": "In Progress" | "Completed" | "Unable to Complete"` (string).
   - Modified error responses return both `"status": false` / `"error"` and `"success": false` / `"message"`; unchanged read endpoints return `"success": false` / `"message"`.
2. **Photo stage field name variance:**
   - `get_activity_instance_detail` returns `photos[].stage`.
   - `upload_activity_photo` returns both `photo.stage` and `photo.photo_stage`.
3. **`photo_rules` in `get_activity_instance_detail` vs `complete_activity_instance`:**
   - `get_activity_instance_detail` only reads `ActivityFormConfiguration.photo_settings` (without filtering `is_active=True`) and returns `{}` when absent, whereas `complete_activity_instance` falls back to `form_schema['photo_settings']` and `ActivityMaster.photo_required`. Mobile clients should inspect both `data.photo_rules` (from detail), `form.form_schema.photo_settings` (from form schema), and `photo_required` (from list) if rendering pre-completion UI hints.
4. **Object-level authorization gaps on two unchanged endpoints:**
   - `get_activity_form_schema` and `report_activity_issue` verify an active employee via `authenticate_employee_request`, but do not verify `check_activity_access(employee, inst)`.
5. **`Rejected` status has no mobile resubmission path:**
   - Although `ProjectActivityInstance.STATUS_CHOICES` labels `'Rejected'` as `'Rejected / Resubmission Required'`, `start`, `upload_activity_photo`, and `complete` currently reject `'Rejected'` with HTTP `400`, and no endpoint resets `'Rejected'` back to `'Pending'` or `'In Progress'`.
6. **Media serving in production:**
   - `photo.file_url` is returned as a relative path (`/media/activity_photos/...`), and Django serves `/media/` only when `settings.DEBUG` is `True`. Production deployments must serve `MEDIA_ROOT` via the reverse proxy or web server.
7. **HTTP method & status code minor inconsistencies:**
   - Read endpoints (`get-employee-activities`, `get-activity-instance-detail`, `get-activity-form-schema`, `get-employee-activity-history`) do not reject `POST` with `405`.
   - Inactive employee returns `401` on `get-employee-activities`, `403` on `/api/login`, and `400` on the remaining activity endpoints.
