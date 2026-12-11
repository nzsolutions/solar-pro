from functools import wraps
from django.shortcuts import redirect
from django.http import JsonResponse, HttpResponseForbidden
from django.contrib import messages
from apps.masters.models import AccessControl
from apps.employees.models import Employee

# Maps module menu_keys to allowed URL names / route name prefixes
# (matching the exact PHP AccessControlController $modules tree and sidebar)
MODULE_ROUTE_MAPPING = {
    'common-dashboard': [
        'admin_dashboard',
        'admin_projects_json',
    ],
    'department-master': [
        'admin_departments_index',
        'admin_departments_store',
        'admin_departments_update',
        'admin_departments_destroy',
    ],
    'designation-master': [
        'admin_designations_index',
        'admin_designations_store',
        'admin_designations_update',
        'admin_designations_destroy',
    ],
    'employee-master': [
        'admin_employees_index',
        'admin_employees_store',
        'admin_employees_edit',
        'admin_employees_update',
        'admin_employees_destroy',
    ],
    'access-control': [
        'admin_access_control_index',
        'admin_access_control_permissions',
        'admin_access_control_save',
    ],
    'smtp-config': [
        'admin_smtp_index',
        'admin_smtp_store',
        'admin_smtp_edit',
        'admin_smtp_update',
        'admin_smtp_destroy',
        'admin_smtp_test',
    ],
    'expense-category-master': [
        'admin_expense_categories_index',
        'admin_expense_categories_store',
        'admin_expense_categories_update',
        'admin_expense_categories_destroy',
    ],
    'stock-category-master': [
        'admin_stock_categories_index',
        'admin_stock_categories_store',
        'admin_stock_categories_update',
        'admin_stock_categories_destroy',
    ],
    'site-master': [
        'admin_sites_index',
        'admin_sites_store',
        'admin_sites_update',
        'admin_sites_destroy',
    ],
    'document-type-master': [
        'admin_document_types_index',
        'admin_document_types_store',
        'admin_document_types_update',
        'admin_document_types_destroy',
    ],
    'attendance-master': [
        'admin_attendance_master_create',
        'admin_attendance_master_store',
    ],
    'activity-master': [
        'admin_activities_index',
        'admin_activities_store',
        'admin_activities_update',
        'admin_activities_toggle_status',
        'admin_activity_form_builder',
        'admin_activity_form_builder_standalone',
        'admin_activity_form_builder_save',
        'admin_activity_form_submit_test',
        'admin_activity_form_get_json',
        'admin_activity_form_evaluate_preview',
        'admin_activity_schedules_index',
        'admin_activity_schedules_store',
        'admin_activity_schedules_update',
        'admin_activity_schedules_destroy',
        'admin_activity_schedules_generate',
        'admin_activity_tasks_update_status',
        'admin_activity_schedules_calendar_events',
    ],
    'activity-scheduling': [
        'admin_activity_schedules_index',
        'admin_activity_schedules_store',
        'admin_activity_schedules_update',
        'admin_activity_schedules_destroy',
        'admin_activity_schedules_generate',
        'admin_activity_tasks_update_status',
        'admin_activity_schedules_calendar_events',
        'admin_reassignment_affected_tasks',
        'admin_reassignment_candidates',
        'admin_reassignment_execute',
        'admin_reassignment_history',
    ],
    'leave-management': [
        'admin_leave_management_index',
        'admin_leave_request_detail',
        'admin_leave_request_approve',
        'admin_leave_request_reject',
    ],
    'project-reports': [
        'admin_projects_report',
        'admin_projects_report_excel',
        'admin_projects_report_pdf',
    ],
    'maintenance-reports': [
        'admin_maintenance_report',
        'admin_maintenance_report_excel',
        'admin_maintenance_report_pdf',
    ],
    'attendance-report': [
        'admin_attendance_report',
        'admin_attendance_report_excel',
        'admin_attendance_report_pdf',
    ],
    'stock-report': [
        'admin_stock_report',
        'admin_stock_report_excel',
        'admin_stock_report_pdf',
    ],
    'expense-report': [
        'admin_expense_report_index',
    ],
    'all-projects': [
        'admin_projects_index',
        'admin_projects_show',
        'admin_projects_edit',
        'admin_projects_update',
        'admin_projects_destroy',
        'admin_projects_documents_remove',
        'admin_projects_stock_categories',
        'admin_projects_stock_items',
    ],
    'add-project': [
        'admin_projects_create',
        'admin_projects_store',
    ],
    'maintenance-charts': [
        'admin_maintenance_index',
    ],
    'employee-expenses': [
        'admin_employee_expenses_index',
        'admin_employee_expenses_update_status',
    ],
    'add-form': [
        'admin_forms_create',
        'admin_forms_store',
    ],
    'all-forms': [
        'admin_forms_index',
        'admin_forms_show',
        'admin_forms_edit',
        'admin_forms_update',
        'admin_forms_destroy',
    ],
    'form-submissions': [
        'admin_form_submissions_index',
        'admin_form_submissions_edit',
        'admin_form_submissions_update',
    ],
    'dashboard-config': [
        'admin_dashboard_config',
        'admin_dashboard_config_save',
        'admin_dashboard_fields',
        'admin_dashboard_section_store',
        'admin_dashboard_section_delete',
        'admin_dashboard_config_backup',
        'admin_dashboard_config_backup_save',
        'admin_dashboard_config_backup_section_store',
        'admin_dashboard_config_backup_section_delete',
        'admin_dashboard_config_backup_section_delete_alt',
        'admin_dashboard_config_backup_fields',
    ],
    'dynamic-dashboard': [
        'admin_dynamic_dashboard',
        'admin_dynamic_dashboard_backup',
        'admin_dashboard_backup_legacy',
    ],
    'stock-dashboard': [
        'admin_stock_dashboard',
    ],
    'opening-stock': [
        'admin_stock_opening_create',
        'admin_stock_opening_store',
        'admin_grn_create',
        'admin_grn_store',
    ],
    'assign-stock': [
        'admin_stock_assign_index',
        'admin_stock_assign_store',
    ],
}

# Reverse lookup: url_name -> required menu_key
URL_NAME_TO_MODULE = {}
for module_key, url_names in MODULE_ROUTE_MAPPING.items():
    for name in url_names:
        URL_NAME_TO_MODULE[name] = module_key


def get_employee_allowed_modules(employee_id):
    """
    Looks up live DB permissions for an employee based on their current designation/role
    and company-level module availability configured by Super Admin.
    """
    from apps.authentication.tenant import get_effective_employee_modules
    employee = Employee.objects.filter(id=employee_id, status='active').first()
    if not employee:
        return []
    return get_effective_employee_modules(employee, MODULE_ROUTE_MAPPING.keys())


def _is_ajax_request(request):
    return (
        request.headers.get('x-requested-with') == 'XMLHttpRequest' or
        request.content_type == 'application/json' or
        'application/json' in request.headers.get('Accept', '') or
        request.path.endswith('-json') or
        '/api/' in request.path
    )


def super_admin_required(view_func):
    """
    Protects Super Admin routes. Only authenticated AdminUser with is_super_admin=True
    and active status can access.
    """
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        from apps.authentication.models import AdminUser
        user_id = request.session.get('user_id')
        is_super = request.session.get('is_super_admin')
        if not user_id or not is_super:
            if _is_ajax_request(request):
                return JsonResponse({'success': False, 'message': 'Super Admin authentication required.'}, status=403)
            messages.error(request, 'Please log in as Super Admin to continue.')
            return redirect('superadmin_login')

        admin = AdminUser.objects.filter(id=user_id, is_super_admin=True, status='active').first()
        if not admin:
            request.session.flush()
            if _is_ajax_request(request):
                return JsonResponse({'success': False, 'message': 'Super Admin account inactive or invalid.'}, status=403)
            messages.error(request, 'Super Admin account is inactive or invalid.')
            return redirect('superadmin_login')

        return view_func(request, *args, **kwargs)

    return _wrapped_view


def admin_required(view_func):
    """
    Protects company application routes by enforcing:
    - Authenticated session (Company Admin or Employee; Super Admin redirected to Super Admin dashboard).
    - Active company check (inactive companies cannot access protected functionality).
    - Super Admin company-level module availability (applies to both Company Admin and Employee).
    - Employee role-level AccessControl permissions (bounded by Super Admin limits).
    """
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        from apps.authentication.models import AdminUser
        from apps.authentication.tenant import (
            get_session_company_id,
            is_company_active,
            is_module_enabled_for_company,
        )

        user_id = request.session.get('user_id')
        if not user_id:
            if _is_ajax_request(request):
                return JsonResponse({'success': False, 'message': 'Authentication required.'}, status=401)
            messages.error(request, 'Please log in to continue.')
            return redirect('admin_login')

        if request.session.get('is_super_admin'):
            if _is_ajax_request(request):
                return JsonResponse({'success': False, 'message': 'Super Admin cannot access company-scoped routes directly.'}, status=403)
            return redirect('superadmin_dashboard')

        company_id = get_session_company_id(request)
        if not company_id or not is_company_active(company_id):
            request.session.flush()
            if _is_ajax_request(request):
                return JsonResponse({'success': False, 'message': 'Your company account is inactive. Contact Super Admin.'}, status=403)
            messages.error(request, 'Your company account is inactive. Contact Super Admin.')
            return redirect('admin_login')

        url_name = getattr(request.resolver_match, 'url_name', '')
        required_module = URL_NAME_TO_MODULE.get(url_name)

        is_admin = request.session.get('is_admin')
        if is_admin == 1:
            admin = AdminUser.objects.filter(id=user_id, company_id=company_id, status='active').first()
            if not admin:
                request.session.flush()
                if _is_ajax_request(request):
                    return JsonResponse({'success': False, 'message': 'Admin account inactive or invalid.'}, status=403)
                messages.error(request, 'Your admin account is inactive.')
                return redirect('admin_login')

            if required_module and not is_module_enabled_for_company(company_id, required_module):
                if _is_ajax_request(request):
                    return JsonResponse({'success': False, 'message': 'This module has been disabled for your company by Super Admin.'}, status=403)
                messages.error(request, 'This module is disabled for your company.')
                if required_module == 'common-dashboard':
                    return HttpResponseForbidden('Dashboard is disabled for your company.')
                return redirect('admin_dashboard')

            return view_func(request, *args, **kwargs)

        if is_admin == 0:
            # Check employee status and company match
            employee = Employee.objects.filter(id=user_id, company_id=company_id).first()
            if not employee or employee.status != 'active':
                request.session.flush()
                if _is_ajax_request(request):
                    return JsonResponse({'success': False, 'message': 'Your account is inactive.'}, status=403)
                messages.error(request, 'Your account is inactive. Contact your admin.')
                return redirect('admin_login')

            # Update session role in case admin changed employee's role
            request.session['role'] = employee.role

            # If the view is explicitly associated with a module, verify company + role permission
            if required_module:
                if not is_module_enabled_for_company(company_id, required_module):
                    if _is_ajax_request(request):
                        return JsonResponse({'success': False, 'message': 'This module is disabled for your company.'}, status=403)
                    messages.error(request, 'This module is disabled for your company.')
                    return redirect('employee_dashboard')

                allowed_modules = get_employee_allowed_modules(user_id)
                if required_module not in allowed_modules:
                    if _is_ajax_request(request):
                        return JsonResponse({'success': False, 'message': 'Access denied. You do not have permission for this module.'}, status=403)

                    messages.error(request, 'Access denied. You do not have permission to access this module.')
                    return redirect('employee_dashboard')

            return view_func(request, *args, **kwargs)

        # Neither admin nor employee
        messages.error(request, 'Please log in to continue.')
        return redirect('admin_login')

    return _wrapped_view


def employee_required(view_func):
    """
    Ensures that the user has an active session, is an Employee (is_admin == 0),
    and belongs to an active company.
    """
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        from apps.authentication.tenant import get_session_company_id, is_company_active
        user_id = request.session.get('user_id')
        is_admin = request.session.get('is_admin')
        company_id = get_session_company_id(request)
        if not user_id or is_admin != 0 or not company_id or not is_company_active(company_id):
            request.session.flush()
            messages.error(request, 'Please log in to continue.')
            return redirect('admin_login')
        return view_func(request, *args, **kwargs)
    return _wrapped_view
