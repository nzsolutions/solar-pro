import json
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.http import JsonResponse
from django.utils.text import slugify
from django.db import IntegrityError, transaction
from django.db.models import Count

from apps.authentication.models import AdminUser
from apps.authentication.hashers import LaravelBcryptPasswordHasher
from apps.authentication.decorators import super_admin_required
from apps.authentication.tenant import (
    get_company_module_configs,
    get_allowed_field_types_for_company,
    is_dynamic_forms_enabled_for_company,
)
from apps.employees.models import Employee
from apps.operations.models import Project
from apps.masters.models import SiteMaster, DesignationMaster, AccessControl
from apps.superadmin.module_registry import (
    ACTION_LABELS,
    discover_module_registry,
    get_module_supported_actions,
    is_legacy_core_module,
)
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

        admin_email = request.POST.get('admin_email', '').strip().lower()
        admin_password = request.POST.get('admin_password', '').strip()
        admin_name = request.POST.get('admin_name', '').strip()

        form_data = {
            'name': name,
            'code': code_raw,
            'contact_person': contact_person,
            'email': email,
            'phone': phone,
            'address': address,
            'gst_number': gst_number or '',
            'registration_number': registration_number or '',
            'status': status,
            'admin_name': admin_name,
            'admin_email': admin_email,
        }

        if not name or not code:
            messages.error(request, 'Company Name and Company Code are required.')
            return render(request, 'superadmin/companies/form.html', {'company': None, 'form_data': form_data})

        if (admin_email and not admin_password) or (admin_password and not admin_email):
            messages.error(request, 'Provide both Admin Email and Admin Password to create the initial Company Admin, or leave both blank.')
            return render(request, 'superadmin/companies/form.html', {'company': None, 'form_data': form_data})

        if Company.objects.filter(name__iexact=name).exists():
            messages.error(request, f'A company with name "{name}" already exists.')
            return render(request, 'superadmin/companies/form.html', {'company': None, 'form_data': form_data})

        if Company.objects.filter(code__iexact=code).exists():
            messages.error(request, f'A company with code "{code}" already exists.')
            return render(request, 'superadmin/companies/form.html', {'company': None, 'form_data': form_data})

        if admin_email and (
            AdminUser.objects.filter(email__iexact=admin_email).exists()
            or Employee.objects.filter(app_username__iexact=admin_email).exists()
        ):
            messages.error(request, f'Login email/username "{admin_email}" is already registered.')
            return render(request, 'superadmin/companies/form.html', {'company': None, 'form_data': form_data})

        logo = request.FILES.get('logo')
        try:
            with transaction.atomic():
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

                # Optionally create exactly one initial Company Admin (Company itself has no login)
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
        except IntegrityError:
            messages.error(request, 'Could not create company due to a duplicate company code/name or admin email.')
            return render(request, 'superadmin/companies/form.html', {'company': None, 'form_data': form_data})

        messages.success(request, f'Company "{company.name}" created successfully.')
        return redirect('superadmin_company_detail', company_id=company.id)

    return render(request, 'superadmin/companies/form.html', {'company': None, 'form_data': {}})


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
        email = request.POST.get('email', '').strip().lower()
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

        if AdminUser.objects.filter(email__iexact=email).exists() or Employee.objects.filter(app_username__iexact=email).exists():
            messages.error(request, f'Email "{email}" is already in use.')
            return render(request, 'superadmin/company_admins/form.html', {'admin_obj': None, 'companies': companies})

        with transaction.atomic():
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
        email = request.POST.get('email', '').strip().lower()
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

        if AdminUser.objects.filter(email__iexact=email).exclude(id=admin_obj.id).exists() or Employee.objects.filter(app_username__iexact=email).exists():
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

    registry = discover_module_registry()
    raw_configs = get_company_module_configs(selected_company.id) if selected_company else {}

    module_groups = []
    enabled_total = 0
    for group_name, items in registry['tree'].items():
        group_rows = []
        for m_key, m_label in items.items():
            meta = registry['modules'][m_key]
            supported = meta['supported_actions']
            default_enabled = meta['legacy_default']
            cfg = raw_configs.get(m_key)
            if cfg is not None:
                is_enabled = bool(cfg['is_enabled'])
                allowed_actions = [a for a in cfg['allowed_actions'] if a in supported]
            else:
                is_enabled = default_enabled
                allowed_actions = list(supported) if default_enabled else []

            if is_enabled:
                enabled_total += 1

            group_rows.append({
                'key': m_key,
                'label': m_label,
                'is_enabled': is_enabled,
                'allowed_actions': allowed_actions,
                'supported_actions': [
                    {
                        'key': act,
                        'label': ACTION_LABELS.get(act, act.title()),
                        'checked': act in allowed_actions,
                    }
                    for act in supported
                ],
                'is_newly_discovered': meta['is_newly_discovered'],
                'routes': meta['routes'],
            })
        module_groups.append({
            'group_name': group_name,
            'all_enabled': all(r['is_enabled'] for r in group_rows) if group_rows else False,
            'items': group_rows,
        })

    roles_data = []
    if selected_company:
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

    discovered_items = [
        registry['modules'][k] for k in registry['newly_discovered'] if k in registry['modules']
    ]

    return render(request, 'superadmin/access_control/index.html', {
        'companies': companies,
        'selected_company': selected_company,
        'module_groups': module_groups,
        'total_modules': len(registry['modules']),
        'enabled_total': enabled_total,
        'discovered_items': discovered_items,
        'unmapped_routes': registry['unmapped_routes'],
        'all_actions': ALL_PERMISSION_ACTIONS,
        'roles_data': roles_data,
        'df_enabled': is_dynamic_forms_enabled_for_company(selected_company.id) if selected_company else True,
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

        registry = discover_module_registry()
        all_valid_keys = list(registry['modules'].keys())

        with transaction.atomic():
            for menu_key in all_valid_keys:
                m_cfg = modules_payload.get(menu_key)
                if m_cfg is None:
                    # Preserve existing or safe default if key omitted from partial payload
                    continue
                is_enabled = bool(m_cfg.get('is_enabled', False))
                supported = registry['modules'][menu_key]['supported_actions']
                raw_actions = m_cfg.get('allowed_actions')
                if isinstance(raw_actions, list):
                    actions = [a for a in raw_actions if a in ALL_PERMISSION_ACTIONS and a in supported]
                elif is_enabled:
                    actions = list(supported)
                else:
                    actions = []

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

    registry = discover_module_registry()
    with transaction.atomic():
        for menu_key, meta in registry['modules'].items():
            # Safe defaults: core legacy modules enabled with supported actions;
            # newly discovered modules remain disabled until Super Admin explicitly authorizes them.
            is_core = meta['legacy_default']
            actions = list(meta['supported_actions']) if is_core else []
            CompanyModuleConfig.objects.update_or_create(
                company=company,
                menu_key=menu_key,
                defaults={'is_enabled': is_core, 'allowed_actions': actions},
            )
    return JsonResponse({
        'success': True,
        'message': f'Default permissions restored for {company.name} (newly discovered modules remain disabled until authorized).',
    })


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
    company_forms_rows = []
    total_company_submissions = 0

    if selected_company:
        df_setting = CompanyDynamicFormSetting.objects.filter(company=selected_company).first()
        allowed_field_types = get_allowed_field_types_for_company(selected_company.id)
        company_forms_qs = DynamicForm.objects.filter(company_id=selected_company.id).order_by('-id')
        sub_counts = dict(
            FormSubmission.objects.filter(company_id=selected_company.id)
            .values_list('form_id')
            .annotate(cnt=Count('id'))
        )
        total_company_submissions = sum(sub_counts.values())
        for f in company_forms_qs:
            company_forms_rows.append({
                'form': f,
                'submission_count': sub_counts.get(f.id, 0),
            })

    templates_qs = GlobalFormTemplate.objects.all().order_by('-updated_at', '-id')
    comp_map = {c.id: c for c in companies}
    assigned_by_tpl = {}
    for df in DynamicForm.objects.filter(source_template_id__isnull=False).order_by('company_id'):
        comp = comp_map.get(df.company_id)
        if comp:
            assigned_by_tpl.setdefault(df.source_template_id, []).append({
                'company': comp,
                'form_id': df.id,
                'source_version': df.source_template_version,
            })

    templates_rows = [
        {
            'template': t,
            'assigned_companies': assigned_by_tpl.get(t.id, []),
            'assigned_count': len(assigned_by_tpl.get(t.id, [])),
        }
        for t in templates_qs
    ]

    return render(request, 'superadmin/dynamic_forms/index.html', {
        'companies': companies,
        'selected_company': selected_company,
        'df_setting': df_setting,
        'df_enabled': df_setting.is_enabled if df_setting else True,
        'allowed_field_types': allowed_field_types,
        'field_type_labels': FIELD_TYPE_LABELS,
        'company_forms_rows': company_forms_rows,
        'company_forms_count': len(company_forms_rows),
        'total_company_submissions': total_company_submissions,
        'templates_rows': templates_rows,
    })


@super_admin_required
def company_dynamic_form_config_save(request):
    if request.method == 'POST':
        company_id = request.POST.get('company_id')
        company = get_object_or_404(Company, id=company_id, is_deleted=False)
        is_enabled = request.POST.get('is_enabled') == '1'
        selected_types = request.POST.getlist('allowed_field_types')
        valid_types = [t for t in selected_types if t in DEFAULT_DYNAMIC_FIELD_TYPES]
        if is_enabled and not valid_types:
            messages.error(request, 'Select at least one permitted field type when Dynamic Forms are enabled.')
            return redirect(f"/superadmin/dynamic-forms?company_id={company.id}")

        existing = CompanyDynamicFormSetting.objects.filter(company=company).first()
        if not valid_types and existing and isinstance(existing.allowed_field_types, list):
            valid_types = list(existing.allowed_field_types)
        elif not valid_types:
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
        is_active = request.POST.get('is_active', '1') == '1'
        schema_raw = request.POST.get('form_schema', '{}')
        try:
            schema = json.loads(schema_raw) if isinstance(schema_raw, str) else schema_raw
            if not isinstance(schema, dict):
                raise ValueError('Schema must be a JSON object.')
        except Exception:
            messages.error(request, 'Invalid JSON in form schema.')
            return render(request, 'superadmin/dynamic_forms/template_form.html', {
                'template': None,
                'name_val': name,
                'desc_val': description,
                'schema_json': schema_raw,
            })

        if not name:
            messages.error(request, 'Template name is required.')
            return render(request, 'superadmin/dynamic_forms/template_form.html', {
                'template': None,
                'name_val': name,
                'desc_val': description,
                'schema_json': json.dumps(schema, indent=2),
            })

        GlobalFormTemplate.objects.create(
            name=name,
            description=description,
            form_schema=schema,
            version=1,
            is_active=is_active,
            created_by=request.session.get('email', 'Super Admin'),
        )
        messages.success(request, f'Global template "{name}" created.')
        return redirect('superadmin_dynamic_forms')

    default_schema = {
        'columns': ['Observation', 'Remark'],
        'sections': [
            {
                'name': 'General Inspection',
                'rows': [
                    {'id': 'cp_1_1', 'name': 'Visual Inspection', 'type': 'ok_nok', 'unit': 'OK / NOK', 'flag_value': 'NOK'}
                ],
            }
        ],
        'flags': [],
    }
    return render(request, 'superadmin/dynamic_forms/template_form.html', {
        'template': None,
        'schema_json': json.dumps(default_schema, indent=2),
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
    existing_map = {
        df.company_id: df
        for df in DynamicForm.objects.filter(source_template_id=template.id)
    }

    if request.method == 'POST':
        if not template.is_active:
            messages.error(request, f'Global template "{template.name}" is inactive and cannot be assigned.')
            return redirect('superadmin_dynamic_forms')

        company_ids = request.POST.getlist('company_ids')
        assigned_count = 0
        skipped_count = 0
        with transaction.atomic():
            for cid_raw in company_ids:
                if not str(cid_raw).isdigit():
                    continue
                company = Company.objects.filter(id=int(cid_raw), is_deleted=False, status='active').first()
                if not company:
                    continue
                if company.id in existing_map or DynamicForm.objects.filter(company_id=company.id, source_template_id=template.id).exists():
                    skipped_count += 1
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

        if assigned_count and skipped_count:
            messages.success(
                request,
                f'Template "{template.name}" (v{template.version}) assigned to {assigned_count} new company(ies); {skipped_count} already had this template.',
            )
        elif assigned_count:
            messages.success(request, f'Template "{template.name}" (v{template.version}) assigned to {assigned_count} company(ies).')
        elif skipped_count:
            messages.warning(request, f'No duplicate copies created: selected company(ies) already have "{template.name}".')
        else:
            messages.warning(request, 'No valid active companies were selected.')
        return redirect('superadmin_dynamic_forms')

    companies = Company.objects.filter(is_deleted=False, status='active').order_by('name')
    company_rows = [
        {
            'company': c,
            'existing_form': existing_map.get(c.id),
        }
        for c in companies
    ]
    return render(request, 'superadmin/dynamic_forms/assign_template.html', {
        'template': template,
        'company_rows': company_rows,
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
    registry = discover_module_registry()
    all_keys = list(registry['modules'].keys())
    rows = []
    for comp in companies:
        configs = get_company_module_configs(comp.id)
        enabled_count = 0
        for k in all_keys:
            if k in configs:
                if configs[k]['is_enabled']:
                    enabled_count += 1
            elif is_legacy_core_module(k):
                enabled_count += 1
        df_setting = CompanyDynamicFormSetting.objects.filter(company=comp).first()
        rows.append({
            'company': comp,
            'enabled_modules': enabled_count,
            'total_modules': len(all_keys),
            'df_enabled': df_setting.is_enabled if df_setting else True,
            'field_types_count': len(get_allowed_field_types_for_company(comp.id)),
        })
    return render(request, 'superadmin/configuration.html', {
        'rows': rows,
        'discovered_count': len(registry['newly_discovered']),
        'unmapped_routes': registry['unmapped_routes'],
    })
