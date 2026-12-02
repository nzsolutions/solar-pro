# SolarPro Mobile API Documentation — New & Modified Activity Endpoints

> **Production Base URL:** `https://solar.softfeedagro.com/`  
> **Scope:** Documents **only newly introduced (0) and modified (4)** mobile APIs verified against `apps/api/urls.py`, `apps/api/views.py`, `apps/operations/models.py`, and `apps/masters/models.py`. All unchanged endpoints are excluded from this API reference.

---

## Table of Contents

1. [Scope Summary](#1-scope-summary)
2. [Authentication & Object-Level Authorization](#2-authentication--object-level-authorization)
3. [Photo Workflow, Sequence & Status Transitions](#3-photo-workflow-sequence--status-transitions)
4. [Authoritative Photo Requirement Precedence](#4-authoritative-photo-requirement-precedence)
5. [Modified API Reference](#5-modified-api-reference)
   - [5.1 Start Activity Instance](#51-start-activity-instance-modified)
   - [5.2 Upload Activity Photo (`Before` / `Intermediate` / `After`)](#52-upload-activity-photo-modified)
   - [5.3 Submit Activity Form](#53-submit-activity-form-modified)
   - [5.4 Complete Activity Instance](#54-complete-activity-instance-modified)
6. [Developer Integration Examples (`https://solar.softfeedagro.com/`)](#6-developer-integration-examples)
7. [Verified Limitations & Backend Notes](#7-verified-limitations--backend-notes)

---

## 1. Scope Summary

| Classification | Count | Endpoints |
|---|---|---|
| **Newly Introduced APIs** | 0 | None (`apps/api/urls.py` unchanged) |
| **Modified APIs** | 4 | `POST https://solar.softfeedagro.com/api/start-activity-instance`<br>`POST https://solar.softfeedagro.com/api/upload-activity-photo`<br>`POST https://solar.softfeedagro.com/api/submit-activity-form`<br>`POST https://solar.softfeedagro.com/api/complete-activity-instance` |

---

## 2. Authentication & Object-Level Authorization

All four modified endpoints are decorated with `@csrf_exempt` and authenticate through `authenticate_activity_employee(request)` → `_resolve_employee_auth(request)` followed by `check_activity_access(employee, inst)`.

### 2.1 Employee Identity Resolution (`_resolve_employee_auth`)
1. **Authenticated Cookie Session (when `request.session['user_id']` exists and `is_admin != 1`):**
   - Resolves the employee strictly from `request.session['user_id']`.
   - Validates that any `emp_id` or `employee_id` sent in query params, POST form data, or JSON body matches the session user's ID; any mismatch returns **HTTP `403 Forbidden`**.
2. **Stateless Mobile Request (no employee session cookie):**
   - Reads `emp_id` or `employee_id` from JSON body, `POST` form fields, or `GET` query params.
   - If both `emp_id` and `employee_id` are supplied with conflicting values, returns **HTTP `403 Forbidden`**.
   - Verifies that the `Employee` exists and `status == 'active'` (otherwise returns **HTTP `400 Bad Request`**).

> **Security Limitation:** The backend does not issue JWT or Bearer tokens on `/api/login` and does not set a session cookie for mobile API logins. Consequently, in stateless requests without a session cookie, identity relies on the client-supplied `emp_id` / `employee_id`. Do **not** treat `emp_id` alone as cryptographic authentication; once resolved, `check_activity_access` prevents Employee A from acting on Employee B's assigned tasks.

### 2.2 Object-Level Authorization (`check_activity_access`)

| Instance Assignment State | Caller Relationship | Outcome |
|---|---|---|
| `inst.assigned_employee_id` is set | `inst.assigned_employee_id == employee.id` | Allowed |
| `inst.assigned_employee_id` is set | Any other employee (including other `field_staff`, `site_manager`, or non-project user) | **`403 Forbidden`** |
| `inst.assigned_employee_id` is `None` | Project `site_manager == employee.id` or `employee.id` in `project.field_staff` | Allowed |
| `inst.assigned_employee_id` is `None` | Employee not in `project.site_manager` or `project.field_staff` | **`403 Forbidden`** |

Standard `403` error payload returned across all four modified endpoints:
```json
{
  "status": false,
  "success": false,
  "error": "You are not authorized to perform actions on this activity.",
  "message": "You are not authorized to perform actions on this activity."
}
```

---

## 3. Photo Workflow, Sequence & Status Transitions

```mermaid
sequenceDiagram
    autonumber
    actor Mobile as Mobile App
    participant API as SolarPro API (solar.softfeedagro.com)
    participant DB as Database & Media Storage

    opt Explicit Start (or claim unassigned task)
        Mobile->>API: POST /api/start-activity-instance { emp_id, instance_id }
        API->>DB: Verify access & status; Pending -> In Progress
        API-->>Mobile: 200 OK { status: "In Progress", actual_start_time }
    end

    rect rgb(255, 235, 238)
        Mobile->>API: POST /api/upload-activity-photo (photo_stage="After", no Before yet)
        API-->>Mobile: 422 ("Before photo must be uploaded before uploading After photo.")
    end

    Mobile->>API: POST /api/upload-activity-photo (photo_stage="Before", photo, GPS)
    API->>DB: Save file & ProjectActivityPhoto; Pending -> In Progress
    API-->>Mobile: 201 Created { status: true, instance_id, activity_status: "In Progress", photo }

    opt Progress Photo
        Mobile->>API: POST /api/upload-activity-photo (photo_stage="Intermediate", photo)
        API->>DB: Verify Before exists; save photo; preserve In Progress
        API-->>Mobile: 201 Created { status: true, instance_id, activity_status: "In Progress", photo }
    end

    Mobile->>API: POST /api/upload-activity-photo (photo_stage="After", photo, GPS)
    API->>DB: Verify Before exists; save photo; preserve In Progress
    API-->>Mobile: 201 Created { status: true, instance_id, activity_status: "In Progress", photo }

    opt Checklist Form Attached
        Mobile->>API: POST /api/submit-activity-form { emp_id, instance_id, submission_data }
        API->>DB: Save FormSubmission & validation_result
        API-->>Mobile: 200 OK { success: true, submission_id, validation_result }
    end

    rect rgb(255, 243, 224)
        Mobile->>API: POST /api/complete-activity-instance (missing required Before/After)
        API-->>Mobile: 422 (captured vs required count)
    end

    Mobile->>API: POST /api/complete-activity-instance { emp_id, instance_id, remarks }
    API->>DB: Validate guards & photo requirements; status -> Completed
    API-->>Mobile: 200 OK { success: true, instance_id, status: "Completed", completed_at }
```

### Status Behavior Matrix (`ProjectActivityInstance.status`)

| Current Status | `start-activity-instance` | `upload-activity-photo` (`Before`) | `upload-activity-photo` (`Intermediate` / `After`) | `complete-activity-instance` |
|---|---|---|---|---|
| `Pending` | Transitions to `In Progress`; sets `actual_start_time` | Transitions to `In Progress`; sets `actual_start_time` | Rejected **`422`** if no `Before` photo; otherwise preserves `Pending` | Allowed only if 0 photos are required by precedence rules |
| `In Progress` | `200` (preserves `actual_start_time`) | `201` (preserves `In Progress` & `actual_start_time`) | `201` if `Before` exists (preserves `In Progress`); else **`422`** | Transitions to `Completed` once photo requirements pass; else **`422`** |
| `Completed` | Rejected **`400`** | Rejected **`400`** | Rejected **`400`** | Rejected **`400`** (timestamps/remarks preserved) |
| `Unable to Complete` | Rejected **`400`** | Rejected **`400`** | Rejected **`400`** | Rejected **`400`** |
| `Exception Reported` | Rejected **`400`** | Rejected **`400`** | Rejected **`400`** | Rejected **`400`** |
| `Under Review` | Rejected **`400`** | Rejected **`400`** | Rejected **`400`** | Rejected **`400`** |
| `Rejected` | Rejected **`400`** | Rejected **`400`** | Rejected **`400`** | Rejected **`400`** |

---

## 4. Authoritative Photo Requirement Precedence

Evaluated by `get_activity_photo_requirements(inst)` inside `POST https://solar.softfeedagro.com/api/complete-activity-instance`:

1. **Priority 1 — Active `ActivityFormConfiguration` → `ActivityFormPhotoSetting`:**
   - Queries `ActivityFormConfiguration` where `activity = inst.activity` and `is_active = True`, then its `ActivityFormPhotoSetting`.
   - If `enable_photo_capture == False`: **no photos are required** (stale `before_photo_required` / `after_photo_required` flags are ignored).
   - If `enable_photo_capture == True`: enforces `before_photo_required` (min `1`) and `after_photo_required` (min `1`).
2. **Priority 2 — Attached Dynamic Form Schema (`inst.project_activity.form.form_schema['photo_settings']`):**
   - Used if Priority 1 has no active `ActivityFormConfiguration` / `ActivityFormPhotoSetting`.
   - Reads `photo_settings` dict: if `enable_photo_capture` is falsy, **no photos are required**; otherwise enforces `before_photo_required` and `after_photo_required` (min `1` each when `True`).
3. **Priority 3 — Legacy Fallback (`ActivityMaster.photo_required`):**
   - Used if neither Priority 1 nor Priority 2 is configured.
   - If `inst.activity.photo_required == True`, requires **at least 1 `Before` and 1 `After` photo**. Otherwise no photos are required.

---

## 5. Modified API Reference

### 5.1 Start Activity Instance *(Modified)*

- **API Name:** Start Activity Instance
- **Full Production URL:** `https://solar.softfeedagro.com/api/start-activity-instance`
- **HTTP Method:** `POST`
- **Purpose:** Transitions a `Pending` activity to `In Progress`, sets `actual_start_time` (if not already set), and assigns `assigned_employee` to the calling employee if previously unassigned.
- **Authentication:** `authenticate_activity_employee` + `check_activity_access`
- **Headers:** `Content-Type: application/json` (also accepts `multipart/form-data` or `application/x-www-form-urlencoded`)
- **Requires Authenticated Employee Session:** No (accepts stateless `emp_id`/`employee_id` or employee cookie session; enforces match if cookie present)

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no employee cookie session) | Authenticated employee ID. Must match session if cookie is active, and `emp_id`/`employee_id` must not conflict. | `12` |
| `instance_id` | integer | Yes | Target `ProjectActivityInstance.id` | `105` |

#### Successful Response (`200 OK`)
```json
{
  "success": true,
  "message": "Activity started successfully.",
  "instance_id": 105,
  "status": "In Progress",
  "actual_start_time": "2026-11-30T10:14:00.123456+05:30"
}
```
- `success` (`boolean`): Always `true` on success.
- `message` (`string`): Confirmation text.
- `instance_id` (`integer`): Persisted `ProjectActivityInstance.id`.
- `status` (`string`): Persisted status (`"In Progress"`).
- `actual_start_time` (`string`): ISO-8601 timestamp when execution began.

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Missing/invalid/unregistered/inactive employee, OR instance is `Completed`, `Unable to Complete`, `Exception Reported`, `Under Review`, or `Rejected` | `{"status": false, "success": false, "error": "Cannot start activity while in 'Unable to Complete' status.", "message": "Cannot start activity while in 'Unable to Complete' status."}` |
| `403` | Employee lacks object-level access, session/`emp_id` mismatch, or conflicting `emp_id`/`employee_id` | `{"status": false, "success": false, "error": "You are not authorized to perform actions on this activity.", "message": "You are not authorized to perform actions on this activity."}` |
| `404` | `ProjectActivityInstance` not found | `{"success": false, "message": "Activity instance not found."}` |
| `405` | HTTP method is not `POST` | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing or non-integer `instance_id` | `{"status": false, "success": false, "error": "instance_id is required.", "message": "instance_id is required."}` |
| `500` | Unexpected server error | `{"success": false, "message": "Error starting activity.", "error": "..."}` |

---

### 5.2 Upload Activity Photo *(Modified)*

- **API Name:** Upload Activity Photo
- **Full Production URL:** `https://solar.softfeedagro.com/api/upload-activity-photo`
- **HTTP Method:** `POST`
- **Purpose:** Uploads `Before`, `Intermediate`, or `After` photo evidence for an activity instance with optional GPS coordinates and capture timestamp. Transitions `Pending` → `In Progress` exclusively on `Before` uploads.
- **Authentication:** `authenticate_activity_employee` + `check_activity_access`
- **Headers / Content-Type:** `multipart/form-data` *(required; reads `request.POST` and `request.FILES`)*
- **Requires Authenticated Employee Session:** No (accepts stateless `emp_id`/`employee_id` or employee cookie session; enforces match if cookie present)

#### Request Parameters (`multipart/form-data`)
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer (string part) | Conditional (Yes if no employee cookie session) | Employee ID | `"12"` |
| `instance_id` | integer (string part) | Yes | Target `ProjectActivityInstance.id` | `"105"` |
| `photo_stage` | string | Yes | Case-insensitive, trimmed stage: `"Before"`, `"Intermediate"`, or `"After"`. Missing or unsupported values return `422`. | `"Before"` |
| `photo` | file (binary) | Yes | Image file (`request.FILES['photo']`). Saved to `media/activity_photos/act_<id>_<stage>_<uuid>.<ext>` (defaults to `.jpg` if no extension). | `@before.jpg` |
| `latitude` | decimal string | No | GPS latitude (`Decimal(11, 8)`). Non-numeric values return `422`. | `"18.5204"` |
| `longitude` | decimal string | No | GPS longitude (`Decimal(11, 8)`). Non-numeric values return `422`. | `"73.8567"` |
| `capture_timestamp` | ISO-8601 string | No | Capture time (`2026-11-30T10:15:00+05:30` or `Z`). Defaults to server `timezone.now()` if omitted or unparseable. | `"2026-11-30T10:15:00+05:30"` |

#### Validation & Consistency Rules
- **No Silent Fallback:** Missing or invalid `photo_stage` (e.g., `""`, `"During"`) is rejected with `422`.
- **Sequence Enforcement:** `After` and `Intermediate` uploads require at least one existing `Before` photo for the same `instance_id`; otherwise rejected with `422` before writing any file.
- **Status Enforcement:** Rejects uploads with `400` when `inst.status` is `Completed`, `Unable to Complete`, `Exception Reported`, `Under Review`, or `Rejected`.
- **Atomic File Safety:** Pre-validation runs before writing to disk; DB record creation and status update run inside `transaction.atomic()`. If DB persistence fails, the newly written file is removed so no orphan remains.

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
- `status` (`boolean`): `true` on upload success.
- `success` (`boolean`): `true` on upload success.
- `instance_id` (`integer`): Persisted `ProjectActivityInstance.id`.
- `activity_status` (`string`): Actual persisted `inst.status` after upload (`"In Progress"` after `Before` upload; preserves `"In Progress"` after `Intermediate` or `After` upload).
- `photo.id` (`integer`): Created `ProjectActivityPhoto.id`.
- `photo.stage` & `photo.photo_stage` (`string`): Normalized stage (`"Before"`, `"Intermediate"`, or `"After"`).
- `photo.file_url` (`string`): Relative path (`/media/...`); prepend `https://solar.softfeedagro.com` to build full URL.
- `photo.capture_timestamp` (`string | null`): ISO-8601 capture timestamp.
- `photo.latitude` / `photo.longitude` (`number | null`): Float GPS values or `null`.
- `photo.created_at` (`string | null`): ISO-8601 server creation timestamp.

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Auth failure, OR activity in terminal/exception status (`Completed`, `Unable to Complete`, `Exception Reported`, `Under Review`, `Rejected`) | `{"status": false, "success": false, "error": "Cannot upload After photo when activity is in 'Completed' status.", "message": "Cannot upload After photo when activity is in 'Completed' status."}` |
| `403` | Unauthorized employee (`check_activity_access`), session/`emp_id` mismatch, or conflicting IDs | `{"status": false, "success": false, "error": "You are not authorized to perform actions on this activity.", "message": "You are not authorized to perform actions on this activity."}` |
| `404` | `ProjectActivityInstance` not found | `{"success": false, "message": "Activity instance not found."}` |
| `405` | Non-`POST` method | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing/invalid `instance_id`, missing `photo`, missing/invalid `photo_stage`, invalid `latitude`/`longitude`, or `After`/`Intermediate` before `Before` | `{"status": false, "success": false, "error": "Before photo must be uploaded before uploading After photo.", "message": "Before photo must be uploaded before uploading After photo."}` |
| `500` | Unexpected disk or DB failure (new file deleted automatically) | `{"success": false, "message": "Error uploading activity photo.", "error": "..."}` |

---

### 5.3 Submit Activity Form *(Modified)*

- **API Name:** Submit Activity Form
- **Full Production URL:** `https://solar.softfeedagro.com/api/submit-activity-form`
- **HTTP Method:** `POST`
- **Purpose:** Evaluates and persists dynamic checklist answers into `FormSubmission` (when `ProjectActivity.form` is attached) and saves `submission_data` & `validation_result` on `ProjectActivityInstance`.
- **Authentication:** `authenticate_activity_employee` + `check_activity_access`
- **Headers / Content-Type:** `Content-Type: application/json` *(required for `submission_data` to be stored as a structured JSON object)*
- **Requires Authenticated Employee Session:** No

#### Request Parameters (`application/json`)
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no employee cookie session) | Employee ID | `12` |
| `instance_id` | integer | Yes | Target `ProjectActivityInstance.id` | `105` |
| `submission_data` | object (`dict`) | Yes | Checklist answers (`sections[].rows[].answers` for matrix forms, or field-keyed values for builder forms) | `{"sections": [...]}` |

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
- `submission_id` (`integer | null`): ID of created `FormSubmission` (`null` if no `DynamicForm` is attached).
- `validation_result` (`object`): Evaluation output (`status`: `"valid"` | `"exception"` | `"error"`, plus optional `errors` and `exceptions`).

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Missing/invalid/unregistered/inactive employee | `{"status": false, "success": false, "error": "Employee ID is required.", "message": "Employee ID is required."}` |
| `403` | Unauthorized employee (`check_activity_access`), session/`emp_id` mismatch, or conflicting IDs | `{"status": false, "success": false, "error": "You are not authorized to perform actions on this activity.", "message": "You are not authorized to perform actions on this activity."}` |
| `404` | `ProjectActivityInstance` not found | `{"success": false, "message": "Activity instance not found."}` |
| `405` | Non-`POST` method | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing `instance_id` / `submission_data`, or non-integer `instance_id` | `{"success": false, "message": "instance_id and submission_data are required."}` |
| `500` | Unexpected server error | `{"success": false, "message": "Error submitting activity form answers.", "error": "..."}` |

---

### 5.4 Complete Activity Instance *(Modified)*

- **API Name:** Complete Activity Instance
- **Full Production URL:** `https://solar.softfeedagro.com/api/complete-activity-instance`
- **HTTP Method:** `POST`
- **Purpose:** Enforces authorization, terminal/exception state guards, and authoritative photo requirements (`get_activity_photo_requirements`), then transitions the activity instance to `Completed`.
- **Authentication:** `authenticate_activity_employee` + `check_activity_access`
- **Headers / Content-Type:** `Content-Type: application/json` (also accepts `application/x-www-form-urlencoded` or `multipart/form-data`)
- **Requires Authenticated Employee Session:** No

#### Request Parameters
| Field | Data Type | Required | Description | Example |
|---|---|---|---|---|
| `emp_id` (or `employee_id`) | integer | Conditional (Yes if no employee cookie session) | Employee ID | `12` |
| `instance_id` | integer | Yes | Target `ProjectActivityInstance.id` | `105` |
| `remarks` | string | No | Optional completion remarks (trimmed; stored only when non-empty) | `"All panels cleaned and verified."` |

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
- `instance_id` (`integer`): Persisted `ProjectActivityInstance.id`.
- `status` (`string`): `"Completed"`.
- `completed_at` (`string`): ISO-8601 `actual_completion_time` timestamp.

#### Error Responses
| HTTP Status | Condition | Example Response |
|---|---|---|
| `400` | Auth failure, OR already `Completed`, OR in `Unable to Complete` / `Exception Reported` / `Under Review` / `Rejected` | `{"status": false, "success": false, "error": "Activity is already completed.", "message": "Activity is already completed."}` |
| `403` | Unauthorized employee (`check_activity_access`), session/`emp_id` mismatch, or conflicting IDs | `{"status": false, "success": false, "error": "You are not authorized to perform actions on this activity.", "message": "You are not authorized to perform actions on this activity."}` |
| `404` | `ProjectActivityInstance` not found | `{"success": false, "message": "Activity instance not found."}` |
| `405` | Non-`POST` method | `{"success": false, "message": "Method not allowed."}` |
| `422` | Missing/invalid `instance_id`, OR missing required `Before` / `After` photo | `{"status": false, "success": false, "error": "Mandatory After Photo is required before completing this activity (captured: 0, required: 1).", "message": "Mandatory After Photo is required before completing this activity (captured: 0, required: 1)."}` |
| `500` | Unexpected server error | `{"success": false, "message": "Error completing activity instance.", "error": "..."}` |

---

## 6. Developer Integration Examples

### 6.1 Start Activity Instance
```bash
curl -X POST "https://solar.softfeedagro.com/api/start-activity-instance" \
  -H "Content-Type: application/json" \
  -d '{
    "emp_id": 12,
    "instance_id": 105
  }'
```

### 6.2 Upload `Before` Photo (`Pending` → `In Progress`)
```bash
curl -X POST "https://solar.softfeedagro.com/api/upload-activity-photo" \
  -F "emp_id=12" \
  -F "instance_id=105" \
  -F "photo_stage=Before" \
  -F "latitude=18.5204" \
  -F "longitude=73.8567" \
  -F "capture_timestamp=2026-11-30T10:15:00+05:30" \
  -F "photo=@/path/to/before_photo.jpg"
```

### 6.3 Upload `Intermediate` Photo (Requires existing `Before` photo)
```bash
curl -X POST "https://solar.softfeedagro.com/api/upload-activity-photo" \
  -F "emp_id=12" \
  -F "instance_id=105" \
  -F "photo_stage=Intermediate" \
  -F "latitude=18.5204" \
  -F "longitude=73.8567" \
  -F "capture_timestamp=2026-11-30T10:35:00+05:30" \
  -F "photo=@/path/to/intermediate_photo.jpg"
```

### 6.4 Upload `After` Photo (Requires existing `Before` photo)
```bash
curl -X POST "https://solar.softfeedagro.com/api/upload-activity-photo" \
  -F "emp_id=12" \
  -F "instance_id=105" \
  -F "photo_stage=After" \
  -F "latitude=18.5204" \
  -F "longitude=73.8567" \
  -F "capture_timestamp=2026-11-30T10:55:00+05:30" \
  -F "photo=@/path/to/after_photo.jpg"
```

### 6.5 Submit Activity Form
```bash
curl -X POST "https://solar.softfeedagro.com/api/submit-activity-form" \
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
              "answers": { "Block 01": "OK", "Remark": "Cleaned" }
            }
          ]
        }
      ]
    }
  }'
```

### 6.6 Complete Activity Instance
```bash
curl -X POST "https://solar.softfeedagro.com/api/complete-activity-instance" \
  -H "Content-Type: application/json" \
  -d '{
    "emp_id": 12,
    "instance_id": 105,
    "remarks": "All panels cleaned and verified."
  }'
```

---

## 7. Verified Limitations & Backend Notes

1. **Stateless Authentication Limitation:** Because `/api/login` does not issue a bearer token or session cookie, stateless requests rely on client-supplied `emp_id`/`employee_id`. Token authentication (e.g., `Authorization: Bearer <token>`) is not currently implemented in `apps/api/views.py`.
2. **Response Key Variance (`status` vs `success`):** `upload_activity_photo` (`201`) uses `"status": true` and `"activity_status": "In Progress"`, whereas `start_activity_instance` (`200`) and `complete_activity_instance` (`200`) use `"success": true` and `"status": "<ActivityStatusString>"`.
3. **File Format / Size Limits:** `upload_activity_photo` does not enforce maximum file size or image MIME allowlists in Python.
4. **Relative Media URLs:** `photo.file_url` returns `/media/activity_photos/...`; prepend `https://solar.softfeedagro.com` in the mobile app.
5. **No Resubmission Reset for `Rejected`:** Execution endpoints reject `Rejected` with `400`, and no API transitions a `Rejected` instance back to `Pending`.
