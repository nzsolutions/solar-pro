import json
from datetime import datetime, timedelta
from django.db import transaction
from django.db.models import Q
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.contrib import messages
from django.views.decorators.csrf import csrf_exempt
from apps.authentication.decorators import admin_required
from apps.authentication.tenant import get_session_company_id, get_allowed_field_types_for_company
from apps.dynamic_forms.models import DynamicForm, FormSubmission, DashboardConfig, DynamicDashboardSectionMaster
from apps.dynamic_forms.flag_service import (
    evaluate_form_submission,
    format_submission_answers,
    get_instance_flag_details,
    _parse_json_dict,
)
from apps.operations.models import Project, ProjectActivityInstance
from apps.employees.models import Employee


def _disallowed_matrix_types(company_id, schema_json):
    """Returns sorted list of checkpoint types in schema_json that are disallowed by CompanyDynamicFormSetting."""
    allowed = set(get_allowed_field_types_for_company(company_id))
    sections = schema_json.get('sections', []) if isinstance(schema_json, dict) else []
    disallowed = set()
    for sec in sections:
        for row in sec.get('rows', []):
            rtype = (row.get('type') or 'text').strip().lower()
            if rtype in ('visual', 'ok_nok'):
                if not (allowed & {'visual', 'ok_nok', 'yes_no', 'boolean', 'select', 'radio'}):
                    disallowed.add(rtype)
            elif rtype not in allowed:
                disallowed.add(rtype)
    return sorted(disallowed)


# ==========================================
# 1. DYNAMIC FORMS CRUD
# ==========================================
@admin_required
def forms_index(request):
    company_id = get_session_company_id(request)
    projects_map = {p.id: p.client_name for p in Project.objects.filter(company_id=company_id)}

    forms_qs = DynamicForm.objects.filter(company_id=company_id).order_by('-created_at')
    forms = []
    for f in forms_qs:
        p_ids = f.project_ids if isinstance(f.project_ids, list) else []
        proj_names = [projects_map.get(int(pid), f"Project #{pid}") for pid in p_ids if str(pid).isdigit()]
        forms.append({
            'id': f.id,
            'form_name': f.form_name,
            'description': f.description,
            'project_names': ", ".join(proj_names),
            'created_at': f.created_at,
            'is_active': f.is_active,
        })

    return render(request, 'admin/forms/index.html', {'forms': forms})


@admin_required
def forms_create(request):
    company_id = get_session_company_id(request)
    projects = Project.objects.filter(company_id=company_id).order_by('client_name')
    return render(request, 'admin/forms/builder.html', {
        'projects': projects,
        'form': None,
        'schema': json.dumps({'columns': [], 'sections': [], 'flags': []}),
        'selectedProjectIds': [],
        'allowedFieldTypes': get_allowed_field_types_for_company(company_id),
    })


@admin_required
def forms_store(request):
    company_id = get_session_company_id(request)
    if request.method == 'POST':
        form_name = request.POST.get('form_name', '').strip()
        description = request.POST.get('description', '')
        schema_raw = request.POST.get('form_schema', '{}')
        project_ids_raw = request.POST.getlist('project_ids[]')

        try:
            schema_json = json.loads(schema_raw) if isinstance(schema_raw, str) else schema_raw
        except Exception:
            schema_json = {'columns': [], 'sections': []}

        disallowed = _disallowed_matrix_types(company_id, schema_json)
        if disallowed:
            messages.error(request, f'Field type(s) {", ".join(disallowed)} are disabled for your company by Super Admin.')
            return redirect('admin_forms_create')

        own_pids = set(Project.objects.filter(company_id=company_id).values_list('id', flat=True))
        p_ids = [int(x) for x in project_ids_raw if x.isdigit() and int(x) in own_pids]

        DynamicForm.objects.create(
            company_id=company_id,
            form_name=form_name,
            description=description,
            form_schema=schema_json,
            project_ids=p_ids,
            version=1,
            is_active=1,
        )

        messages.success(request, f'Form "{form_name}" created successfully.')
        return redirect('admin_forms_index')
    return redirect('admin_forms_create')


@admin_required
def forms_show(request, id):
    company_id = get_session_company_id(request)
    form = get_object_or_404(DynamicForm, id=id, company_id=company_id)
    schema = form.form_schema if isinstance(form.form_schema, dict) else json.loads(form.form_schema or '{}')
    if not isinstance(schema, dict):
        schema = {'columns': [], 'sections': []}

    columns = schema.get('columns') or []
    sections = schema.get('sections') or []

    # Pull latest submission if exists to show sample values
    latest_sub = FormSubmission.objects.filter(form_id=id).order_by('-created_at').first()
    sub_answers_by_pos = {}
    sub_answers_by_name = {}

    if latest_sub:
        answers = latest_sub.submission_data if isinstance(latest_sub.submission_data, dict) else json.loads(latest_sub.submission_data or '{}')
        if isinstance(answers, dict):
            if not columns and answers.get('columns'):
                columns = answers.get('columns')
            for s_idx, sec in enumerate(answers.get('sections', [])):
                sec_name = sec.get('name', '').strip()
                for r_idx, r in enumerate(sec.get('rows', [])):
                    r_name = r.get('name', '').strip()
                    row_vals = r.get('answers') or r.get('values') or {}
                    if isinstance(row_vals, dict):
                        sub_answers_by_pos[(s_idx, r_idx)] = row_vals
                        if sec_name and r_name:
                            sub_answers_by_name[(sec_name, r_name)] = row_vals

    # Prepare display structure with column-matched cells
    display_sections = []
    for s_idx, sec in enumerate(sections):
        sec_name = sec.get('name', '')
        display_rows = []
        for r_idx, r in enumerate(sec.get('rows', [])):
            r_name = r.get('name', '')
            r_type = r.get('type', 'text')
            r_unit = r.get('unit', '')

            # Resolve answers if submission exists
            row_vals = sub_answers_by_pos.get((s_idx, r_idx)) or sub_answers_by_name.get((sec_name.strip(), r_name.strip()), {})

            cells = []
            for col in columns:
                val = row_vals.get(col, '')
                val_str = str(val).strip() if val is not None else ''
                cells.append({
                    'col': col,
                    'value': val_str,
                    'is_ok': val_str.upper() == 'OK',
                    'is_nok': val_str.upper() == 'NOK',
                })

            display_rows.append({
                'name': r_name,
                'type': r_type,
                'unit': r_unit,
                'cells': cells,
            })

        display_sections.append({
            'name': sec_name,
            'rows': display_rows,
        })

    # Get linked project names
    project_names = []
    if form.project_ids:
        p_ids = form.project_ids if isinstance(form.project_ids, list) else []
        projects = Project.objects.filter(id__in=[int(x) for x in p_ids if str(x).isdigit()])
        project_names = [p.client_name for p in projects]

    submission_count = FormSubmission.objects.filter(form_id=id).count()

    latest_emp_name = None
    if latest_sub:
        emp = Employee.objects.filter(id=latest_sub.emp_id).first()
        latest_emp_name = emp.name if emp else f'Employee #{latest_sub.emp_id}'

    return render(request, 'admin/forms/show.html', {
        'form': form,
        'schema': {'columns': columns, 'sections': display_sections},
        'latest_sub': latest_sub,
        'latest_emp_name': latest_emp_name,
        'submission_count': submission_count,
        'project_names': project_names,
    })


@admin_required
def forms_edit(request, id):
    company_id = get_session_company_id(request)
    form = get_object_or_404(DynamicForm, id=id, company_id=company_id)
    projects = Project.objects.filter(company_id=company_id).order_by('client_name')
    schema = form.form_schema if isinstance(form.form_schema, dict) else json.loads(form.form_schema or '{}')
    selected_pids = form.project_ids if isinstance(form.project_ids, list) else []

    return render(request, 'admin/forms/builder.html', {
        'form': form,
        'schema': json.dumps(schema),
        'projects': projects,
        'selectedProjectIds': selected_pids,
        'allowedFieldTypes': get_allowed_field_types_for_company(company_id),
    })


@admin_required
def forms_update(request, id):
    company_id = get_session_company_id(request)
    form = get_object_or_404(DynamicForm, id=id, company_id=company_id)
    if request.method == 'POST':
        form_name = request.POST.get('form_name', '').strip()
        description = request.POST.get('description', '')
        schema_raw = request.POST.get('form_schema', '{}')
        project_ids_raw = request.POST.getlist('project_ids[]')

        try:
            schema_json = json.loads(schema_raw) if isinstance(schema_raw, str) else schema_raw
        except Exception:
            schema_json = form.form_schema

        disallowed = _disallowed_matrix_types(company_id, schema_json)
        if disallowed:
            messages.error(request, f'Field type(s) {", ".join(disallowed)} are disabled for your company by Super Admin.')
            return redirect('admin_forms_edit', id=id)

        own_pids = set(Project.objects.filter(company_id=company_id).values_list('id', flat=True))
        p_ids = [int(x) for x in project_ids_raw if x.isdigit() and int(x) in own_pids]

        if schema_json != form.form_schema:
            form.version = (form.version or 1) + 1
        form.form_name = form_name
        form.description = description
        form.form_schema = schema_json
        form.project_ids = p_ids
        form.save()

        messages.success(request, f'Form "{form_name}" updated successfully.')
        return redirect('admin_forms_index')
    return redirect('admin_forms_edit', id=id)


@admin_required
def forms_destroy(request, id):
    company_id = get_session_company_id(request)
    form = get_object_or_404(DynamicForm, id=id, company_id=company_id)
    name = form.form_name
    form.delete()
    messages.success(request, f'Form "{name}" deleted successfully.')
    return redirect('admin_forms_index')


# ==========================================
# 2. FORM SUBMISSIONS
# ==========================================
def _reconcile_unlinked_activity_submissions(company_id):
    """
    Ensures any ProjectActivityInstance with submitted form data and an attached
    DynamicForm (on ProjectActivity or ActivityMaster) is linked to a single
    FormSubmission record so it appears in Admin -> Form Submissions without duplicates.
    """
    unlinked_qs = (
        ProjectActivityInstance.objects.filter(
            Q(company_id=company_id) | Q(project__company_id=company_id),
            form_submission__isnull=True,
        )
        .exclude(submission_data={})
        .exclude(submission_data__isnull=True)
        .select_related('project', 'activity', 'activity__form', 'project_activity', 'project_activity__form')
    )

    for inst in unlinked_qs:
        sub_data = _parse_json_dict(inst.submission_data)
        if not sub_data:
            continue

        form = inst.project_activity.form or (inst.activity.form if inst.activity else None)
        if not form and sub_data.get('form_id') and str(sub_data.get('form_id')).isdigit():
            form = DynamicForm.objects.filter(id=int(sub_data['form_id'])).first()
        if not form:
            continue

        with transaction.atomic():
            locked_inst = ProjectActivityInstance.objects.select_for_update().filter(id=inst.id).first()
            if not locked_inst or locked_inst.form_submission_id is not None:
                continue

            is_flg, flg_dets = evaluate_form_submission(form.form_schema, sub_data)
            emp_id = locked_inst.submitted_by_id or locked_inst.assigned_employee_id or 0
            sub_company_id = (
                locked_inst.company_id
                or (locked_inst.project.company_id if locked_inst.project else None)
                or company_id
            )
            sub = FormSubmission.objects.create(
                company_id=sub_company_id,
                form_id=form.id,
                project_id=locked_inst.project_id,
                emp_id=emp_id,
                submission_data=sub_data,
                is_flagged=is_flg,
                flagged_details=flg_dets,
            )
            orig_dt = locked_inst.submitted_at or locked_inst.updated_at or locked_inst.created_at
            if orig_dt:
                FormSubmission.objects.filter(id=sub.id).update(created_at=orig_dt)

            locked_inst.form_submission = sub
            locked_inst.save(update_fields=['form_submission', 'updated_at'])


@admin_required
def form_submissions_index(request):
    company_id = request.session.get('company_id') or 1
    _reconcile_unlinked_activity_submissions(company_id)

    activity_sub_ids = list(
        ProjectActivityInstance.objects.filter(
            Q(company_id=company_id) | Q(project__company_id=company_id),
            form_submission_id__isnull=False,
        ).values_list('form_submission_id', flat=True)
    )

    subs_qs = FormSubmission.objects.filter(
        Q(company_id=company_id) | Q(id__in=activity_sub_ids)
    ).order_by('-created_at', '-id')

    # Filters
    emp_search = request.GET.get('employee_name', '').strip().lower()
    proj_filter = request.GET.get('project_id')
    form_filter = request.GET.get('form_id')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')

    if proj_filter and proj_filter.isdigit():
        subs_qs = subs_qs.filter(project_id=int(proj_filter))
    if form_filter and form_filter.isdigit():
        subs_qs = subs_qs.filter(form_id=int(form_filter))
    if date_from:
        subs_qs = subs_qs.filter(created_at__date__gte=date_from)
    if date_to:
        subs_qs = subs_qs.filter(created_at__date__lte=date_to)

    subs_list = list(subs_qs)
    sub_ids = [s.id for s in subs_list]

    linked_instances = (
        ProjectActivityInstance.objects.filter(form_submission_id__in=sub_ids)
        .select_related('project', 'activity', 'assigned_employee', 'submitted_by')
        .prefetch_related('photos')
    ) if sub_ids else []
    sub_to_instance = {inst.form_submission_id: inst for inst in linked_instances}

    forms_map = {f.id: f.form_name for f in DynamicForm.objects.filter(company_id=company_id)}
    emps_map = {e.id: e.name for e in Employee.objects.filter(company_id=company_id)}
    projs_map = {p.id: (p.project_name or p.client_name) for p in Project.objects.filter(company_id=company_id)}

    submissions = []
    for sub in subs_list:
        inst = sub_to_instance.get(sub.id)
        emp_name = emps_map.get(sub.emp_id)
        if not emp_name and inst:
            if inst.submitted_by:
                emp_name = inst.submitted_by.name
            elif inst.assigned_employee:
                emp_name = inst.assigned_employee.name
        emp_name = emp_name or '—'

        if emp_search and emp_search not in emp_name.lower():
            continue

        sub_data = _parse_json_dict(sub.submission_data)
        photo_ev = sub_data.get('photo_evidence', {}) if isinstance(sub_data, dict) else {}
        before_cnt = len(photo_ev.get('before_photos', [])) if isinstance(photo_ev, dict) else 0
        after_cnt = len(photo_ev.get('after_photos', [])) if isinstance(photo_ev, dict) else 0
        gps_info = sub_data.get('gps_coordinates') if isinstance(sub_data, dict) else None
        has_gps = bool(isinstance(gps_info, dict) and gps_info.get('latitude'))

        if inst:
            inst_photos = list(inst.photos.all())
            if before_cnt == 0:
                before_cnt = sum(1 for p in inst_photos if p.photo_stage == 'Before')
            if after_cnt == 0:
                after_cnt = sum(1 for p in inst_photos if p.photo_stage == 'After')
            if not has_gps:
                has_gps = any(p.latitude is not None and p.longitude is not None for p in inst_photos)

        project_name = projs_map.get(sub.project_id, '—')
        if project_name == '—' and inst and inst.project:
            project_name = inst.project.project_name or inst.project.client_name

        activity_name = inst.activity.activity_title if inst and inst.activity else '—'
        submission_status = inst.status if inst else ('Flagged' if getattr(sub, 'is_flagged', False) else 'Submitted')
        submitted_dt = (inst.submitted_at if inst and inst.submitted_at else sub.created_at)

        submissions.append({
            'id': sub.id,
            'form_id': sub.form_id,
            'form_name': forms_map.get(sub.form_id, f"Form #{sub.form_id}"),
            'employee_name': emp_name,
            'project_name': project_name,
            'activity_name': activity_name,
            'activity_id': inst.activity_id if inst else None,
            'instance_id': inst.id if inst else None,
            'scheduled_date': inst.scheduled_date if inst else None,
            'submission_status': submission_status,
            'is_activity_submission': bool(inst),
            'created_at': submitted_dt,
            'before_photos_count': before_cnt,
            'after_photos_count': after_cnt,
            'has_gps': has_gps,
            'gps_info': gps_info,
            'is_flagged': bool(getattr(sub, 'is_flagged', False)),
            'flagged_details': getattr(sub, 'flagged_details', []) or [],
        })

    projects = Project.objects.filter(company_id=company_id).order_by('project_name', 'client_name')

    return render(request, 'admin/forms/submissions.html', {
        'submissions': submissions,
        'projects': projects,
    })


@admin_required
def form_submissions_edit(request, id):
    company_id = get_session_company_id(request)
    submission = get_object_or_404(FormSubmission, id=id, company_id=company_id)
    form = get_object_or_404(DynamicForm, id=submission.form_id, company_id=company_id)
    employee = Employee.objects.filter(id=submission.emp_id, company_id=company_id).first()
    project = Project.objects.filter(id=submission.project_id, company_id=company_id).first()
    linked_instance = (
        ProjectActivityInstance.objects.filter(form_submission_id=submission.id, company_id=company_id)
        .select_related('project', 'activity', 'project_activity', 'project_activity__form', 'assigned_employee', 'submitted_by')
        .prefetch_related('photos')
        .first()
    )

    schema = _parse_json_dict(submission.form_schema_snapshot or form.form_schema)
    answers = _parse_json_dict(submission.submission_data)

    photo_evidence = answers.get('photo_evidence', {}) if isinstance(answers, dict) else {}
    before_photos = list(photo_evidence.get('before_photos', [])) if isinstance(photo_evidence, dict) else []
    after_photos = list(photo_evidence.get('after_photos', [])) if isinstance(photo_evidence, dict) else []
    field_photos = answers.get('field_photos', {}) if isinstance(answers, dict) else {}
    gps_coordinates = answers.get('gps_coordinates') if isinstance(answers, dict) else None
    timestamps = answers.get('timestamps') if isinstance(answers, dict) else None
    fields_dict = answers.get('fields', {}) if isinstance(answers, dict) else {}
    inspection_details = answers.get('inspection_details', {}) if isinstance(answers, dict) else {}

    if linked_instance:
        inst_photos = list(linked_instance.photos.all())
        if not before_photos:
            before_photos = [
                {
                    'url': f'/media/{p.photo_file}',
                    'filename': f'Before Photo #{p.id}',
                    'timestamp': p.capture_timestamp.strftime('%d %b %Y, %I:%M %p') if p.capture_timestamp else (p.created_at.strftime('%d %b %Y, %I:%M %p') if p.created_at else 'Captured'),
                }
                for p in inst_photos if p.photo_stage == 'Before'
            ]
        if not after_photos:
            after_photos = [
                {
                    'url': f'/media/{p.photo_file}',
                    'filename': f'After Photo #{p.id}',
                    'timestamp': p.capture_timestamp.strftime('%d %b %Y, %I:%M %p') if p.capture_timestamp else (p.created_at.strftime('%d %b %Y, %I:%M %p') if p.created_at else 'Captured'),
                }
                for p in inst_photos if p.photo_stage == 'After'
            ]
        if not gps_coordinates:
            for p in inst_photos:
                if p.latitude is not None and p.longitude is not None:
                    gps_coordinates = {'latitude': float(p.latitude), 'longitude': float(p.longitude)}
                    break

    formatted_submission = format_submission_answers(schema, answers, form.form_name)
    flagged_checkpoints = (
        get_instance_flag_details(linked_instance)
        if linked_instance
        else (submission.flagged_details if submission.is_flagged else [])
    )

    resolved_emp_name = employee.name if employee else (
        linked_instance.submitted_by.name if linked_instance and linked_instance.submitted_by else (
            linked_instance.assigned_employee.name if linked_instance and linked_instance.assigned_employee else '—'
        )
    )
    resolved_project_name = (
        (project.project_name or project.client_name) if project else (
            (linked_instance.project.project_name or linked_instance.project.client_name)
            if linked_instance and linked_instance.project else '—'
        )
    )

    return render(request, 'admin/forms/submission-edit.html', {
        'submission': submission,
        'form': form,
        'linked_instance': linked_instance,
        'activity_name': linked_instance.activity.activity_title if linked_instance and linked_instance.activity else None,
        'submission_status': linked_instance.status if linked_instance else ('Flagged' if submission.is_flagged else 'Submitted'),
        'employee_name': resolved_emp_name,
        'project_name': resolved_project_name,
        'schema': schema,
        'answers': answers,
        'schema_json': json.dumps(schema),
        'answers_json': json.dumps(answers),
        'formattedSubmission': formatted_submission,
        'flaggedCheckpoints': flagged_checkpoints,
        'before_photos': before_photos,
        'after_photos': after_photos,
        'field_photos': field_photos,
        'gps_coordinates': gps_coordinates,
        'timestamps': timestamps,
        'fields_dict': fields_dict,
        'inspection_details': inspection_details,
    })


@admin_required
def form_submissions_update(request, id):
    company_id = get_session_company_id(request)
    submission = get_object_or_404(FormSubmission, id=id, company_id=company_id)
    if request.method == 'POST':
        sub_raw = request.POST.get('submission_data', '{}')
        try:
            sub_json = json.loads(sub_raw) if isinstance(sub_raw, str) else sub_raw
        except Exception:
            sub_json = submission.submission_data

        submission.submission_data = sub_json
        form = DynamicForm.objects.filter(id=submission.form_id, company_id=company_id).first()
        if form:
            is_flg, flg_dets = evaluate_form_submission(form.form_schema, sub_json)
            submission.is_flagged = is_flg
            submission.flagged_details = flg_dets
        submission.save()
        messages.success(request, 'Submission updated successfully.')
        return redirect('admin_form_submissions_index')
    return redirect('admin_form_submissions_edit', id=id)


# ==========================================
# 3. DYNAMIC DASHBOARD & CONFIG
# ==========================================
@admin_required
def dashboard_config_index(request):
    company_id = request.session.get('company_id', 1)
    forms = DynamicForm.objects.filter(company_id=company_id)
    sections = DynamicDashboardSectionMaster.objects.filter(company_id=company_id).order_by('created_at')
    cfg = DashboardConfig.objects.filter(company_id=company_id).first()
    saved_config = cfg.config_json if cfg else '[]'

    sections_list = [{'id': s.id, 'section_name': s.section_name} for s in sections]

    return render(request, 'admin/dynamic-dashboard/dashboard-config.html', {
        'forms': forms,
        'savedConfig': saved_config,
        'sections': json.dumps(sections_list),
    })


@admin_required
def dashboard_config_save(request):
    if request.method == 'POST':
        company_id = request.session.get('company_id', 1)
        cfg_json = request.POST.get('config_json', '[]')

        DashboardConfig.objects.update_or_create(
            company_id=company_id,
            defaults={'config_json': cfg_json}
        )
        messages.success(request, 'Dashboard Configuration Saved!')
    return redirect('admin_dashboard_config')


@admin_required
def dashboard_section_store(request):
    """AJAX: Create a new dashboard section."""
    if request.method == 'POST':
        try:
            data = json.loads(request.body.decode('utf-8'))
        except Exception:
            data = {}
        section_name = (data.get('section_name') or '').strip()
        if not section_name:
            return JsonResponse({'success': False, 'message': 'Section name is required.'}, status=422)

        company_id = request.session.get('company_id', 1)
        sec = DynamicDashboardSectionMaster.objects.create(
            company_id=company_id,
            section_name=section_name,
        )
        return JsonResponse({'success': True, 'section': {'id': sec.id, 'section_name': sec.section_name}})
    return JsonResponse({'success': False}, status=405)


@admin_required
def dashboard_section_delete(request, section_id):
    """AJAX: Delete a dashboard section."""
    if request.method == 'DELETE':
        company_id = get_session_company_id(request)
        sec = DynamicDashboardSectionMaster.objects.filter(id=section_id, company_id=company_id).first()
        if not sec:
            return JsonResponse({'success': False, 'message': 'Section not found.'}, status=404)
        sec.delete()
        return JsonResponse({'success': True})
    return JsonResponse({'success': False}, status=405)


@admin_required
def get_form_fields(request, formId):
    company_id = get_session_company_id(request)
    form = DynamicForm.objects.filter(id=formId, company_id=company_id).first()
    if not form:
        return JsonResponse([], safe=False)

    schema = form.form_schema if isinstance(form.form_schema, dict) else json.loads(form.form_schema or '{}')
    fields = []

    for sec in schema.get('sections', []):
        for row in sec.get('rows', []):
            if row.get('type') == 'number':
                for col in schema.get('columns', []):
                    fields.append({
                        'id': f"{row.get('name')}|{col}",
                        'label': f"{sec.get('name')} -> {row.get('name')} ({col})"
                    })

    return JsonResponse(fields, safe=False)


@admin_required
def dynamic_dashboard(request):
    company_id = request.session.get('company_id', 1)
    filter_mode = request.GET.get('filter', 'daily')
    project_id = request.GET.get('project_id')

    projects = Project.objects.filter(company_id=company_id)
    sections_qs = DynamicDashboardSectionMaster.objects.filter(company_id=company_id).order_by('created_at')
    cfg = DashboardConfig.objects.filter(company_id=company_id).first()
    try:
        graphs = json.loads(cfg.config_json) if cfg and cfg.config_json else []
        if not isinstance(graphs, list):
            graphs = []
    except Exception:
        graphs = []

    subs_qs = FormSubmission.objects.filter(company_id=company_id)
    if project_id and project_id.isdigit():
        subs_qs = subs_qs.filter(project_id=int(project_id))
    submissions = list(subs_qs.order_by('created_at'))

    chart_data = []

    for graph in graphs:
        form_id = graph.get('form_id')
        field_str = graph.get('field', '')
        parts = field_str.split('|')
        if len(parts) != 2:
            continue
        row_name, col_name = parts[0], parts[1]

        grouped = {}
        min_val = None
        max_val = None

        for sub in submissions:
            if str(sub.form_id) != str(form_id):
                continue

            dt = sub.created_at
            if filter_mode == 'weekly':
                start_of_week = dt.date() - timedelta(days=dt.weekday())
                date_key = start_of_week.strftime('%d %b %Y')
            elif filter_mode == 'monthly':
                date_key = dt.strftime('%b %Y')
            else:
                date_key = dt.strftime('%d %b %Y')

            s_data = sub.submission_data if isinstance(sub.submission_data, dict) else json.loads(sub.submission_data or '{}')

            val = None
            for sec in s_data.get('sections', []):
                for r in sec.get('rows', []):
                    if r.get('name') == row_name:
                        ans = r.get('answers') or r.get('values', {})
                        val = ans.get(col_name)
                        break
                if val is not None:
                    break

            try:
                num_val = float(val)
            except (ValueError, TypeError):
                continue

            if date_key not in grouped:
                grouped[date_key] = {'sum': 0.0, 'count': 0}
            grouped[date_key]['sum'] += num_val
            grouped[date_key]['count'] += 1

            if min_val is None or num_val < min_val:
                min_val = num_val
            if max_val is None or num_val > max_val:
                max_val = num_val

        labels = []
        vals = []
        for k, st in grouped.items():
            labels.append(k)
            vals.append(round(st['sum'] / st['count'], 2))

        chart_data.append({
            'config': graph,
            'labels': labels,
            'values': vals,
            'min': max(0, min_val - (min_val * 0.1)) if min_val is not None else 0,
            'max': (max_val + (max_val * 0.1)) if max_val is not None else 100,
        })

    # Group chart_data by section
    section_map = {str(s.id): s.section_name for s in sections_qs}
    grouped_by_section = {}
    for idx, item in enumerate(chart_data):
        sid = str(item['config'].get('section_id', ''))
        sec_name = section_map.get(sid, 'Other')
        if sec_name not in grouped_by_section:
            grouped_by_section[sec_name] = []
        grouped_by_section[sec_name].append({'index': idx, 'data': item})

    # Build ordered sections list (ordered sections first, then 'Other')
    ordered_sections = []
    for s in sections_qs:
        if s.section_name in grouped_by_section:
            ordered_sections.append({'name': s.section_name, 'items': grouped_by_section[s.section_name]})
    if 'Other' in grouped_by_section:
        ordered_sections.append({'name': 'Other', 'items': grouped_by_section['Other']})

    return render(request, 'admin/dynamic-dashboard/dynamic-dashboard.html', {
        'chartData': chart_data,
        'orderedSections': ordered_sections,
        'projects': projects,
        'filterMode': filter_mode,
        'projectId': project_id or '',
    })


# ==========================================
# 4. BACKUP (TEST) DYNAMIC DASHBOARD & CONFIG
# ==========================================
@admin_required
def dashboard_config_backup_index(request):
    company_id = request.session.get('company_id', 1)
    forms_qs = DynamicForm.objects.filter(company_id=company_id)
    cfg = DashboardConfig.objects.filter(company_id=company_id).first()
    saved_config = cfg.config_json if cfg and cfg.config_json else '[]'

    sections_qs = DynamicDashboardSectionMaster.objects.filter(company_id=company_id).order_by('id')
    sections_list = [{'id': s.id, 'section_name': s.section_name} for s in sections_qs]
    forms_list = [{'id': f.id, 'form_name': f.form_name} for f in forms_qs]

    return render(request, 'admin/dynamic-dashboard/dashboard-config-backup.html', {
        'forms': forms_qs,
        'forms_json': json.dumps(forms_list),
        'savedConfig': saved_config,
        'sections': sections_qs,
        'sections_json': json.dumps(sections_list),
    })


@admin_required
def dashboard_config_backup_save(request):
    if request.method == 'POST':
        company_id = request.session.get('company_id', 1)
        cfg_json = request.POST.get('config_json', '[]')
        DashboardConfig.objects.update_or_create(
            company_id=company_id,
            defaults={'config_json': cfg_json}
        )
        messages.success(request, 'Dashboard Configuration Saved!')
    return redirect('admin_dashboard_config_backup')


@admin_required
def dashboard_backup_section_store(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body.decode('utf-8'))
        except Exception:
            data = request.POST
        name = (data.get('section_name') or '').strip()
        if not name:
            return JsonResponse({'success': False, 'message': 'Please enter a section name'}, status=422)
        company_id = request.session.get('company_id', 1)
        sec = DynamicDashboardSectionMaster.objects.create(
            company_id=company_id,
            section_name=name
        )
        return JsonResponse({'success': True, 'section': {'id': sec.id, 'section_name': sec.section_name}})
    return JsonResponse({'success': False}, status=405)


@admin_required
def dashboard_backup_section_delete(request, section_id):
    if request.method in ('DELETE', 'POST'):
        company_id = get_session_company_id(request)
        sec = DynamicDashboardSectionMaster.objects.filter(id=section_id, company_id=company_id).first()
        if not sec:
            return JsonResponse({'success': False, 'message': 'Could not delete section'}, status=404)
        sec.delete()
        return JsonResponse({'success': True})
    return JsonResponse({'success': False}, status=405)


@admin_required
def dynamic_dashboard_backup(request):
    company_id = request.session.get('company_id', 1)
    filter_mode = request.GET.get('filter', 'daily')
    project_id = request.GET.get('project_id')

    projects = Project.objects.filter(company_id=company_id)
    sections_qs = DynamicDashboardSectionMaster.objects.filter(company_id=company_id).order_by('id')
    cfg = DashboardConfig.objects.filter(company_id=company_id).first()
    try:
        graphs = json.loads(cfg.config_json) if cfg and cfg.config_json else []
        if not isinstance(graphs, list):
            graphs = []
    except Exception:
        graphs = []

    subs_qs = FormSubmission.objects.filter(company_id=company_id)
    if project_id and project_id.isdigit():
        subs_qs = subs_qs.filter(project_id=int(project_id))
    submissions = list(subs_qs.order_by('created_at'))

    chart_data = []

    for graph in graphs:
        form_id = graph.get('form_id')
        field_str = graph.get('field', '')
        parts = field_str.split('|')
        if len(parts) != 2:
            continue
        row_name, col_name = parts[0], parts[1]

        grouped = {}
        min_val = None
        max_val = None

        for sub in submissions:
            if str(sub.form_id) != str(form_id):
                continue

            dt = sub.created_at
            if filter_mode == 'weekly':
                start_of_week = dt.date() - timedelta(days=dt.weekday())
                date_key = start_of_week.strftime('%d %b %Y')
            elif filter_mode == 'monthly':
                date_key = dt.strftime('%b %Y')
            else:
                date_key = dt.strftime('%d %b %Y')

            s_data = sub.submission_data if isinstance(sub.submission_data, dict) else json.loads(sub.submission_data or '{}')

            val = None
            for sec in s_data.get('sections', []):
                for r in sec.get('rows', []):
                    if r.get('name') == row_name:
                        ans = r.get('answers') or r.get('values', {})
                        val = ans.get(col_name)
                        break
                if val is not None:
                    break

            try:
                num_val = float(val)
            except (ValueError, TypeError):
                continue

            if date_key not in grouped:
                grouped[date_key] = {'sum': 0.0, 'count': 0}
            grouped[date_key]['sum'] += num_val
            grouped[date_key]['count'] += 1

            if min_val is None or num_val < min_val:
                min_val = num_val
            if max_val is None or num_val > max_val:
                max_val = num_val

        labels = []
        vals = []
        for k, st in grouped.items():
            labels.append(k)
            vals.append(round(st['sum'] / st['count'], 2))

        chart_data.append({
            'config': graph,
            'labels': labels,
            'values': vals,
            'min': max(0, min_val - (min_val * 0.1)) if min_val is not None else 0,
            'max': (max_val + (max_val * 0.1)) if max_val is not None else 100,
        })

    # Group chart_data by section exactly matching Laravel DynamicDashboardBackupController
    grouped_by_sec = {}
    for idx, d in enumerate(chart_data):
        sid = str(d['config'].get('section_id') or '')
        if sid not in grouped_by_sec:
            grouped_by_sec[sid] = []
        grouped_by_sec[sid].append({'index': idx, 'data': d})

    ordered = []
    known_ids = set()
    for s in sections_qs:
        s_id_str = str(s.id)
        known_ids.add(s_id_str)
        if s_id_str in grouped_by_sec:
            ordered.append({'name': s.section_name, 'items': grouped_by_sec[s_id_str]})

    others = []
    for sid, items in grouped_by_sec.items():
        if sid not in known_ids:
            others.extend(items)
    if others:
        ordered.append({'name': 'Other', 'items': others})

    return render(request, 'admin/dynamic-dashboard/dynamic-dashboard-backup.html', {
        'chartData': chart_data,
        'chartData_json': json.dumps(chart_data),
        'ordered': ordered,
        'projects': projects,
        'filterMode': filter_mode,
        'projectId': project_id or '',
        'sections': sections_qs,
    })
