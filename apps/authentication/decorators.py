from functools import wraps
from django.shortcuts import redirect
from django.http import JsonResponse, HttpResponseForbidden
from django.contrib import messages
from apps.masters.models import AccessControl
from apps.employees.models import Employee
from apps.superadmin.module_registry import (
    get_core_route_mapping,
    get_all_module_keys,
    get_route_requirements,
)

# Canonical route mapping derived from centralized module_registry (no duplicate dicts)
MODULE_ROUTE_MAPPING = get_core_route_mapping()

# Reverse lookup: url_name -> required menu_key
URL_NAME_TO_MODULE = {}
for _module_key, _url_names in MODULE_ROUTE_MAPPING.items():
    for _name in _url_names:
        URL_NAME_TO_MODULE[_name] = _module_key


def get_employee_allowed_modules(employee_id):
    """
    Looks up live DB permissions for an employee based on their current designation/role
    and company-level module availability configured by Super Admin.
    """
    from apps.authentication.tenant import get_effective_employee_modules
    employee = Employee.objects.filter(id=employee_id, status='active').first()
    if not employee:
        return []
    return get_effective_employee_modules(employee, get_all_module_keys(include_discovered=True))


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
            has_route_permission,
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
        requirements = get_route_requirements(url_name)
        required_module = URL_NAME_TO_MODULE.get(url_name) or (requirements[0][0] if requirements else None)

        is_admin = request.session.get('is_admin')
        if is_admin == 1:
            admin = AdminUser.objects.filter(id=user_id, company_id=company_id, status='active').first()
            if not admin:
                request.session.flush()
                if _is_ajax_request(request):
                    return JsonResponse({'success': False, 'message': 'Admin account inactive or invalid.'}, status=403)
                messages.error(request, 'Your admin account is inactive.')
                return redirect('admin_login')

            if requirements:
                if not any(is_module_enabled_for_company(company_id, mkey) for mkey, _ in requirements):
                    if _is_ajax_request(request):
                        return JsonResponse({'success': False, 'message': 'This module has been disabled for your company by Super Admin.'}, status=403)
                    return HttpResponseForbidden('This module is disabled for your company. Contact Super Admin.')
                if not has_route_permission(request, requirements):
                    if _is_ajax_request(request):
                        return JsonResponse({'success': False, 'message': 'Action not permitted for your company.'}, status=403)
                    return HttpResponseForbidden('You do not have permission to perform this action for your company.')
            elif required_module and not is_module_enabled_for_company(company_id, required_module):
                if _is_ajax_request(request):
                    return JsonResponse({'success': False, 'message': 'This module has been disabled for your company by Super Admin.'}, status=403)
                return HttpResponseForbidden('This module is disabled for your company.')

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

            # If the view is associated with a module, verify company + activity + role permission
            if requirements:
                if not any(is_module_enabled_for_company(company_id, mkey) for mkey, _ in requirements):
                    if _is_ajax_request(request):
                        return JsonResponse({'success': False, 'message': 'This module is disabled for your company.'}, status=403)
                    return HttpResponseForbidden('This module is disabled for your company.')

                if not has_route_permission(request, requirements):
                    if _is_ajax_request(request):
                        return JsonResponse({'success': False, 'message': 'Access denied. You do not have permission for this action.'}, status=403)
                    return HttpResponseForbidden('Access denied. You do not have permission to perform this action.')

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
