import json
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.http import JsonResponse
from django.utils.text import slugify
from django.db.models import Count

from apps.authentication.models import AdminUser
from apps.authentication.hashers import LaravelBcryptPasswordHasher
from apps.authentication.decorators import super_admin_required
from apps.authentication.tenant import get_company_module_configs, get_allowed_field_types_for_company
from apps.employees.models import Employee
from apps.operations.models import Project
from apps.masters.models import SiteMaster, DesignationMaster, AccessControl
from apps.masters.views import MODULE_TREE
from apps.dynamic_forms.models import DynamicForm, FormSubmission
from apps.superadmin.models import (
    ALL_PERMISSION_ACTIONS,
    DEFAULT_DYNAMIC_FIELD_TYPES,
    Company,
    CompanyDynamicFormSetting,
    CompanyModuleConfig,
    GlobalFormTemplate,
)

hasher = LaravelBcryptPasswordHasher()

FIELD_TYPE_LABELS = [
    ('text', 'Text'),
    ('textarea', 'Textarea'),
    ('number', 'Number'),
    ('email', 'Email'),
    ('date', 'Date'),
    ('select', 'Dropdown'),
    ('radio', 'Radio'),
    ('checkbox', 'Checkbox'),
    ('file', 'File Upload'),
    ('image', 'Image Upload'),
    ('boolean', 'Boolean / Toggle'),
    ('short_text', 'Activity: Short Text'),
    ('long_text', 'Activity: Long Text'),
    ('yes_no', 'Activity: Yes/No'),
    ('dropdown', 'Activity: Dropdown'),
    ('multiple_choice', 'Activity: Multiple Choice'),
    ('time', 'Activity: Time'),
    ('photo_capture', 'Activity: Photo Capture'),
]


# ==========================================
# 1. SUPER ADMIN AUTHENTICATION
# ==========================================
def superadmin_login_view(request):
    if request.method == 'GET':
        if request.session.get('user_id') and request.session.get('is_super_admin'):
            return redirect('superadmin_dashboard')
        return render(request, 'superadmin/login.html')

    email = request.POST.get('email', '').strip()
    password = request.POST.get('password', '').strip()

    if not email or not password:
        messages.error(request, 'Email and password are required.')
        return render(request, 'superadmin/login.html')

    admin = AdminUser.objects.filter(email=email, is_super_admin=True).first()
    if admin and hasher.verify(password, admin.password):
        if admin.status != 'active':
            messages.error(request, 'Your Super Admin account is inactive.')
            return render(request, 'superadmin/login.html')

        request.session.flush()
        request.session['user_id'] = admin.id
        request.session['email'] = admin.email
        request.session['name'] = admin.name or 'Super Admin'
        request.session['is_admin'] = 1
        request.session['is_super_admin'] = True
        request.session['company_id'] = None
        messages.success(request, 'Welcome to Super Admin Console!')
        return redirect('superadmin_dashboard')

    messages.error(request, 'Invalid Super Admin credentials.')
    return render(request, 'superadmin/login.html')


def superadmin_logout_view(request):
    request.session.flush()
    messages.success(request, 'Logged out of Super Admin Console.')
    return redirect('superadmin_login')


# ==========================================
# 2. SUPER ADMIN DASHBOARD
# ==========================================
@super_admin_required
def superadmin_dashboard(request):
    companies_qs = Company.objects.filter(is_deleted=False).order_by('id')
    total_companies = companies_qs.count()
    active_companies = companies_qs.filter(status='active').count()
    inactive_companies = companies_qs.filter(status='inactive').count()
    total_sites = SiteMaster.objects.count()
    total_projects = Project.objects.count()
    total_employees = Employee.objects.count()

    site_counts = dict(SiteMaster.objects.values('company_id').annotate(c=Count('id')).values_list('company_id', 'c'))
    project_counts = dict(Project.objects.values('company_id').annotate(c=Count('id')).values_list('company_id', 'c'))
    employee_counts = dict(Employee.objects.values('company_id').annotate(c=Count('id')).values_list('company_id', 'c'))
    form_counts = dict(DynamicForm.objects.values('company_id').annotate(c=Count('id')).values_list('company_id', 'c'))
    admin_counts = dict(
        AdminUser.objects.filter(is_super_admin=False, company_id__isnull=False)
        .values('company_id').annotate(c=Count('id')).values_list('company_id', 'c')
    )

    company_rows = []
    for comp in companies_qs:
        company_rows.append({
            'company': comp,
            'sites': site_counts.get(comp.id, 0),
            'projects': project_counts.get(comp.id, 0),
            'employees': employee_counts.get(comp.id, 0),
            'forms': form_counts.get(comp.id, 0),
            'admins': admin_counts.get(comp.id, 0),
        })

    return render(request, 'superadmin/dashboard.html', {
        'total_companies': total_companies,
        'active_companies': active_companies,
        'inactive_companies': inactive_companies,
        'total_sites': total_sites,
        'total_projects': total_projects,
        'total_employees': total_employees,
        'company_rows': company_rows,
    })


# ==========================================
# 3. COMPANY MANAGEMENT
# ==========================================
@super_admin_required
def company_list(request):
    search = request.GET.get('search', '').strip()
    status_filter = request.GET.get('status', '').strip()
    qs = Company.objects.filter(is_deleted=False).order_by('-id')
    if search:
        qs = qs.filter(name__icontains=search) | qs.filter(code__icontains=search)
        qs = qs.filter(is_deleted=False).distinct().order_by('-id')
    if status_filter in ('active', 'inactive'):
        qs = qs.filter(status=status_filter)

    return render(request, 'superadmin/companies/index.html', {
        'companies': qs,
        'search': search,
        'status_filter': status_filter,
    })


@super_admin_required
def company_create(request):
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        code_raw = request.POST.get('code', '').strip()
        code = slugify(code_raw or name)
        contact_person = request.POST.get('contact_person', '').strip()
        email = request.POST.get('email', '').strip()
        phone = request.POST.get('phone', '').strip()
        address = request.POST.get('address', '').strip()
        gst_number = request.POST.get('gst_number', '').strip() or None
        registration_number = request.POST.get('registration_number', '').strip() or None
        status = request.POST.get('status', 'active')
        if status not in ('active', 'inactive'):
            status = 'active'

        admin_email = request.POST.get('admin_email', '').strip()
        admin_password = request.POST.get('admin_password', '').strip()
        admin_name = request.POST.get('admin_name', '').strip()

        if not name or not code:
            messages.error(request, 'Company Name and Company Code are required.')
            return render(request, 'superadmin/companies/form.html', {'company': None})

        if Company.objects.filter(name__iexact=name).exists():
            messages.error(request, f'A company with name "{name}" already exists.')
            return render(request, 'superadmin/companies/form.html', {'company': None})

        if Company.objects.filter(code__iexact=code).exists():
            messages.error(request, f'A company with code "{code}" already exists.')
            return render(request, 'superadmin/companies/form.html', {'company': None})

        if admin_email and AdminUser.objects.filter(email=admin_email).exists():
            messages.error(request, f'Admin email "{admin_email}" is already registered.')
            return render(request, 'superadmin/companies/form.html', {'company': None})

        logo = request.FILES.get('logo')
        company = Company.objects.create(
            name=name,
            code=code,
            logo=logo,
            contact_person=contact_person,
            email=email,
            phone=phone,
            address=address,
            gst_number=gst_number,
            registration_number=registration_number,
            status=status,
        )

        # Initialize default dynamic form settings
        CompanyDynamicFormSetting.objects.get_or_create(
            company=company,
            defaults={'is_enabled': True, 'allowed_field_types': list(DEFAULT_DYNAMIC_FIELD_TYPES)},
        )

        # Optionally create initial Company Admin
        if admin_email and admin_password:
            AdminUser.objects.create(
                name=admin_name or f'{name} Admin',
                email=admin_email,
                password=hasher.encode(admin_password),
                company_id=company.id,
                is_admin=1,
                is_super_admin=False,
                status='active',
            )

        messages.success(request, f'Company "{company.name}" created successfully.')
        return redirect('superadmin_company_detail', company_id=company.id)

    return render(request, 'superadmin/companies/form.html', {'company': None})


@super_admin_required
def company_detail(request, company_id):
    company = get_object_or_404(Company, id=company_id, is_deleted=False)
    admins = AdminUser.objects.filter(company_id=company.id, is_super_admin=False).order_by('-id')
    stats = {
        'sites': SiteMaster.objects.filter(company_id=company.id).count(),
        'projects': Project.objects.filter(company_id=company.id).count(),
        'employees': Employee.objects.filter(company_id=company.id).count(),
        'forms': DynamicForm.objects.filter(company_id=company.id).count(),
        'submissions': FormSubmission.objects.filter(company_id=company.id).count(),
        'roles': DesignationMaster.objects.filter(company_id=company.id).count(),
    }
    return render(request, 'superadmin/companies/detail.html', {
        'company': company,
        'admins': admins,
        'stats': stats,
    })


@super_admin_required
def company_edit(request, company_id):
    company = get_object_or_404(Company, id=company_id, is_deleted=False)
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        code_raw = request.POST.get('code', '').strip()
        code = slugify(code_raw or name)
        status = request.POST.get('status', company.status)
        if status not in ('active', 'inactive'):
            status = company.status

        if not name or not code:
            messages.error(request, 'Company Name and Company Code are required.')
            return render(request, 'superadmin/companies/form.html', {'company': company})

        if Company.objects.filter(name__iexact=name).exclude(id=company.id).exists():
            messages.error(request, f'Another company with name "{name}" already exists.')
            return render(request, 'superadmin/companies/form.html', {'company': company})

        if Company.objects.filter(code__iexact=code).exclude(id=company.id).exists():
            messages.error(request, f'Another company with code "{code}" already exists.')
            return render(request, 'superadmin/companies/form.html', {'company': company})

        company.name = name
        company.code = code
        company.contact_person = request.POST.get('contact_person', '').strip()
        company.email = request.POST.get('email', '').strip()
        company.phone = request.POST.get('phone', '').strip()
        company.address = request.POST.get('address', '').strip()
        company.gst_number = request.POST.get('gst_number', '').strip() or None
        company.registration_number = request.POST.get('registration_number', '').strip() or None
        company.status = status
        if request.FILES.get('logo'):
            company.logo = request.FILES['logo']
        company.save()

        messages.success(request, f'Company "{company.name}" updated successfully.')
        return redirect('superadmin_company_detail', company_id=company.id)

    return render(request, 'superadmin/companies/form.html', {'company': company})


@super_admin_required
def company_toggle_status(request, company_id):
    if request.method == 'POST':
        company = get_object_or_404(Company, id=company_id, is_deleted=False)
        company.status = 'inactive' if company.status == 'active' else 'active'
        company.save(update_fields=['status', 'updated_at'])
        messages.success(request, f'Company "{company.name}" is now {company.status}.')
    return redirect(request.META.get('HTTP_REFERER') or 'superadmin_companies')


# ==========================================
# 4. COMPANY ADMIN MANAGEMENT
# ==========================================
@super_admin_required
def company_admin_list(request):
    company_filter = request.GET.get('company_id', '').strip()
    qs = AdminUser.objects.filter(is_super_admin=False).order_by('-id')
    if company_filter.isdigit():
        qs = qs.filter(company_id=int(company_filter))

    companies = {c.id: c for c in Company.objects.filter(is_deleted=False)}
    rows = [{'admin': a, 'company': companies.get(a.company_id)} for a in qs]

    return render(request, 'superadmin/company_admins/index.html', {
        'rows': rows,
        'companies': companies.values(),
        'company_filter': company_filter,
    })


@super_admin_required
def company_admin_create(request):
    companies = Company.objects.filter(is_deleted=False).order_by('name')
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '').strip()
        company_id_raw = request.POST.get('company_id', '').strip()
        status = request.POST.get('status', 'active')
        if status not in ('active', 'inactive'):
            status = 'active'

        if not email or not password or not company_id_raw.isdigit():
            messages.error(request, 'Company, Email, and Password are required.')
            return render(request, 'superadmin/company_admins/form.html', {'admin_obj': None, 'companies': companies})

        company = Company.objects.filter(id=int(company_id_raw), is_deleted=False).first()
        if not company:
            messages.error(request, 'Selected company does not exist.')
            return render(request, 'superadmin/company_admins/form.html', {'admin_obj': None, 'companies': companies})

        if AdminUser.objects.filter(email=email).exists():
            messages.error(request, f'Email "{email}" is already in use.')
            return render(request, 'superadmin/company_admins/form.html', {'admin_obj': None, 'companies': companies})

        AdminUser.objects.create(
            name=name or f'{company.name} Admin',
            email=email,
            password=hasher.encode(password),
            company_id=company.id,
            is_admin=1,
            is_super_admin=False,
            status=status,
        )
        messages.success(request, f'Company Admin "{email}" created for {company.name}.')
        return redirect('superadmin_company_admins')

    return render(request, 'superadmin/company_admins/form.html', {'admin_obj': None, 'companies': companies})


@super_admin_required
def company_admin_edit(request, admin_id):
    admin_obj = get_object_or_404(AdminUser, id=admin_id, is_super_admin=False)
    companies = Company.objects.filter(is_deleted=False).order_by('name')
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '').strip()
        company_id_raw = request.POST.get('company_id', '').strip()
        status = request.POST.get('status', admin_obj.status)
        if status not in ('active', 'inactive'):
            status = admin_obj.status

        if not email or not company_id_raw.isdigit():
            messages.error(request, 'Company and Email are required.')
            return render(request, 'superadmin/company_admins/form.html', {'admin_obj': admin_obj, 'companies': companies})

        company = Company.objects.filter(id=int(company_id_raw), is_deleted=False).first()
        if not company:
            messages.error(request, 'Selected company does not exist.')
            return render(request, 'superadmin/company_admins/form.html', {'admin_obj': admin_obj, 'companies': companies})

        if AdminUser.objects.filter(email=email).exclude(id=admin_obj.id).exists():
            messages.error(request, f'Email "{email}" is already in use.')
            return render(request, 'superadmin/company_admins/form.html', {'admin_obj': admin_obj, 'companies': companies})

        admin_obj.name = name
        admin_obj.email = email
        admin_obj.company_id = company.id
        admin_obj.status = status
        if password:
            admin_obj.password = hasher.encode(password)
        admin_obj.save()
        messages.success(request, f'Company Admin "{admin_obj.email}" updated.')
        return redirect('superadmin_company_admins')

    return render(request, 'superadmin/company_admins/form.html', {'admin_obj': admin_obj, 'companies': companies})


@super_admin_required
def company_admin_toggle_status(request, admin_id):
    if request.method == 'POST':
        admin_obj = get_object_or_404(AdminUser, id=admin_id, is_super_admin=False)
        admin_obj.status = 'inactive' if admin_obj.status == 'active' else 'active'
        admin_obj.save(update_fields=['status', 'updated_at'])
        messages.success(request, f'Admin "{admin_obj.email}" is now {admin_obj.status}.')
    return redirect('superadmin_company_admins')


# ==========================================
# 5. ACCESS CONTROL MANAGEMENT
# ==========================================
@super_admin_required
def access_control_manage(request):
    companies = Company.objects.filter(is_deleted=False).order_by('name')
    selected_company_id = request.GET.get('company_id', '')
    selected_company = None
    if selected_company_id.isdigit():
        selected_company = companies.filter(id=int(selected_company_id)).first()
    if not selected_company:
        selected_company = companies.first()

    module_configs = {}
    roles_data = []
    if selected_company:
        raw_configs = get_company_module_configs(selected_company.id)
        for category, items in MODULE_TREE.items():
            for m_key, m_label in items.items():
                cfg = raw_configs.get(m_key, {'is_enabled': True, 'allowed_actions': list(ALL_PERMISSION_ACTIONS)})
                module_configs[m_key] = cfg

        roles = DesignationMaster.objects.filter(company_id=selected_company.id).order_by('designation_name')
        for r in roles:
            ac_keys = list(
                AccessControl.objects.filter(company_id=selected_company.id, role_id=r.id)
                .values_list('menu_key', flat=True)
            )
            roles_data.append({
                'role': r,
                'menu_keys': ac_keys,
            })

    return render(request, 'superadmin/access_control/index.html', {
        'companies': companies,
        'selected_company': selected_company,
        'module_tree': MODULE_TREE,
        'module_configs': module_configs,
        'all_actions': ALL_PERMISSION_ACTIONS,
        'roles_data': roles_data,
    })


@super_admin_required
def access_control_save(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Method not allowed'}, status=405)

    try:
        data = json.loads(request.body) if request.body else request.POST
        company_id = data.get('company_id')
        modules_payload = data.get('modules', {})

        company = Company.objects.filter(id=company_id, is_deleted=False).first()
        if not company:
            return JsonResponse({'success': False, 'message': 'Company not found'}, status=404)

        all_valid_keys = {k for items in MODULE_TREE.values() for k in items.keys()}

        for menu_key in all_valid_keys:
            m_cfg = modules_payload.get(menu_key, {})
            is_enabled = bool(m_cfg.get('is_enabled', False))
            actions = [a for a in m_cfg.get('allowed_actions', []) if a in ALL_PERMISSION_ACTIONS]
            if is_enabled and not actions:
                actions = list(ALL_PERMISSION_ACTIONS)

            CompanyModuleConfig.objects.update_or_create(
                company=company,
                menu_key=menu_key,
                defaults={
                    'is_enabled': is_enabled,
                    'allowed_actions': actions,
                },
            )

        return JsonResponse({'success': True, 'message': f'Access control updated for {company.name}.'})
    except Exception as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=500)


@super_admin_required
def access_control_restore_defaults(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Method not allowed'}, status=405)
    company_id = request.POST.get('company_id') or (json.loads(request.body).get('company_id') if request.body else None)
    company = Company.objects.filter(id=company_id, is_deleted=False).first()
    if not company:
        return JsonResponse({'success': False, 'message': 'Company not found'}, status=404)

    all_valid_keys = {k for items in MODULE_TREE.values() for k in items.keys()}
    for menu_key in all_valid_keys:
        CompanyModuleConfig.objects.update_or_create(
            company=company,
            menu_key=menu_key,
            defaults={'is_enabled': True, 'allowed_actions': list(ALL_PERMISSION_ACTIONS)},
        )
    return JsonResponse({'success': True, 'message': f'Default permissions restored for {company.name}.'})


# ==========================================
# 6. DYNAMIC FORMS & GLOBAL TEMPLATES
# ==========================================
@super_admin_required
def dynamic_forms_manage(request):
    companies = Company.objects.filter(is_deleted=False).order_by('name')
    selected_company_id = request.GET.get('company_id', '')
    selected_company = None
    if selected_company_id.isdigit():
        selected_company = companies.filter(id=int(selected_company_id)).first()
    if not selected_company:
        selected_company = companies.first()

    df_setting = None
    allowed_field_types = list(DEFAULT_DYNAMIC_FIELD_TYPES)
    company_forms = []

    if selected_company:
        df_setting = CompanyDynamicFormSetting.objects.filter(company=selected_company).first()
        allowed_field_types = get_allowed_field_types_for_company(selected_company.id)
        company_forms = DynamicForm.objects.filter(company_id=selected_company.id).order_by('-id')

    templates = GlobalFormTemplate.objects.all().order_by('-updated_at', '-id')

    return render(request, 'superadmin/dynamic_forms/index.html', {
        'companies': companies,
        'selected_company': selected_company,
        'df_setting': df_setting,
        'df_enabled': df_setting.is_enabled if df_setting else True,
        'allowed_field_types': allowed_field_types,
        'field_type_labels': FIELD_TYPE_LABELS,
        'company_forms': company_forms,
        'templates': templates,
    })


@super_admin_required
def company_dynamic_form_config_save(request):
    if request.method == 'POST':
        company_id = request.POST.get('company_id')
        company = get_object_or_404(Company, id=company_id, is_deleted=False)
        is_enabled = request.POST.get('is_enabled') == '1'
        selected_types = request.POST.getlist('allowed_field_types')
        valid_types = [t for t in selected_types if t in DEFAULT_DYNAMIC_FIELD_TYPES]
        if not valid_types:
            valid_types = list(DEFAULT_DYNAMIC_FIELD_TYPES)

        CompanyDynamicFormSetting.objects.update_or_create(
            company=company,
            defaults={
                'is_enabled': is_enabled,
                'allowed_field_types': valid_types,
            },
        )
        messages.success(request, f'Dynamic form configuration updated for {company.name}.')
        return redirect(f"/superadmin/dynamic-forms?company_id={company.id}")
    return redirect('superadmin_dynamic_forms')


@super_admin_required
def global_template_create(request):
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()
        schema_raw = request.POST.get('form_schema', '{}')
        try:
            schema = json.loads(schema_raw) if isinstance(schema_raw, str) else schema_raw
            if not isinstance(schema, dict):
                schema = {'columns': [], 'sections': []}
        except Exception:
            schema = {'columns': [], 'sections': []}

        if not name:
            messages.error(request, 'Template name is required.')
            return render(request, 'superadmin/dynamic_forms/template_form.html', {'template': None})

        GlobalFormTemplate.objects.create(
            name=name,
            description=description,
            form_schema=schema,
            version=1,
            is_active=True,
            created_by=request.session.get('email', 'Super Admin'),
        )
        messages.success(request, f'Global template "{name}" created.')
        return redirect('superadmin_dynamic_forms')

    return render(request, 'superadmin/dynamic_forms/template_form.html', {
        'template': None,
        'schema_json': json.dumps({'columns': [], 'sections': [], 'flags': []}, indent=2),
    })


@super_admin_required
def global_template_edit(request, template_id):
    template = get_object_or_404(GlobalFormTemplate, id=template_id)
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()
        schema_raw = request.POST.get('form_schema', '{}')
        is_active = request.POST.get('is_active', '1') == '1'
        try:
            schema = json.loads(schema_raw) if isinstance(schema_raw, str) else schema_raw
            if not isinstance(schema, dict):
                schema = {'columns': [], 'sections': []}
        except Exception:
            messages.error(request, 'Invalid JSON in form schema.')
            return render(request, 'superadmin/dynamic_forms/template_form.html', {
                'template': template,
                'schema_json': schema_raw,
            })

        if not name:
            messages.error(request, 'Template name is required.')
            return render(request, 'superadmin/dynamic_forms/template_form.html', {
                'template': template,
                'schema_json': json.dumps(schema, indent=2),
            })

        # Increment version; NEVER silently overwrite existing company forms
        template.name = name
        template.description = description
        template.form_schema = schema
        template.version = (template.version or 1) + 1
        template.is_active = is_active
        template.save()

        messages.success(request, f'Global template "{template.name}" updated to v{template.version}. Existing company forms were not overwritten.')
        return redirect('superadmin_dynamic_forms')

    return render(request, 'superadmin/dynamic_forms/template_form.html', {
        'template': template,
        'schema_json': json.dumps(template.form_schema or {'columns': [], 'sections': []}, indent=2),
    })


@super_admin_required
def global_template_assign(request, template_id):
    template = get_object_or_404(GlobalFormTemplate, id=template_id)
    if request.method == 'POST':
        company_ids = request.POST.getlist('company_ids')
        assigned_count = 0
        for cid_raw in company_ids:
            if not str(cid_raw).isdigit():
                continue
            company = Company.objects.filter(id=int(cid_raw), is_deleted=False).first()
            if not company:
                continue
            # Create an independent copy for this company
            DynamicForm.objects.create(
                company_id=company.id,
                form_name=template.name,
                description=template.description,
                form_schema=json.loads(json.dumps(template.form_schema or {})),
                project_ids=[],
                version=1,
                source_template_id=template.id,
                source_template_version=template.version,
                is_active=1,
            )
            assigned_count += 1

        messages.success(request, f'Template "{template.name}" (v{template.version}) assigned to {assigned_count} company(ies).')
        return redirect('superadmin_dynamic_forms')

    companies = Company.objects.filter(is_deleted=False, status='active').order_by('name')
    return render(request, 'superadmin/dynamic_forms/assign_template.html', {
        'template': template,
        'companies': companies,
    })


@super_admin_required
def company_form_inspect(request, form_id):
    form_obj = get_object_or_404(DynamicForm, id=form_id)
    company = Company.objects.filter(id=form_obj.company_id).first()
    submission_count = FormSubmission.objects.filter(form_id=form_obj.id, company_id=form_obj.company_id).count()
    return render(request, 'superadmin/dynamic_forms/inspect_form.html', {
        'form_obj': form_obj,
        'company': company,
        'submission_count': submission_count,
        'schema_json': json.dumps(form_obj.form_schema or {}, indent=2),
    })


# ==========================================
# 7. COMPANY CONFIGURATION OVERVIEW
# ==========================================
@super_admin_required
def company_configuration_overview(request):
    companies = Company.objects.filter(is_deleted=False).order_by('name')
    rows = []
    all_keys = [k for items in MODULE_TREE.values() for k in items.keys()]
    for comp in companies:
        configs = get_company_module_configs(comp.id)
        enabled_count = sum(1 for k in all_keys if configs.get(k, {}).get('is_enabled', True))
        df_setting = CompanyDynamicFormSetting.objects.filter(company=comp).first()
        rows.append({
            'company': comp,
            'enabled_modules': enabled_count,
            'total_modules': len(all_keys),
            'df_enabled': df_setting.is_enabled if df_setting else True,
            'field_types_count': len(get_allowed_field_types_for_company(comp.id)),
        })
    return render(request, 'superadmin/configuration.html', {'rows': rows})
