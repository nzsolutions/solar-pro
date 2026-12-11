from apps.employees.models import Employee
from apps.superadmin.module_registry import get_all_module_keys
from apps.authentication.tenant import (
    get_active_company,
    get_company_enabled_modules,
    get_effective_employee_modules,
    get_session_company_id,
)


def allowed_modules_processor(request):
    """
    Context processor providing:
    - allowedModules: list of enabled module keys for Company Admin (bounded by Super Admin)
      and Employee (bounded by Super Admin + AccessControl), or None for Super Admin.
    - is_super_admin: bool
    - current_company: active Company instance or None
    """
    user_id = request.session.get('user_id')
    if not user_id:
        return {'allowedModules': [], 'is_super_admin': False, 'current_company': None}

    if request.session.get('is_super_admin'):
        return {'allowedModules': None, 'is_super_admin': True, 'current_company': None}

    company_id = get_session_company_id(request)
    company = get_active_company(company_id)
    if not company:
        return {'allowedModules': [], 'is_super_admin': False, 'current_company': None}

    is_admin = request.session.get('is_admin')
    all_keys = get_all_module_keys(include_discovered=True)

    if is_admin == 1:
        allowed = get_company_enabled_modules(company.id, all_keys)
        return {'allowedModules': allowed, 'is_super_admin': False, 'current_company': company}

    employee = Employee.objects.filter(id=user_id, company_id=company.id, status='active').first()
    allowed = get_effective_employee_modules(employee, all_keys) if employee else []

    return {'allowedModules': allowed, 'is_super_admin': False, 'current_company': company}
