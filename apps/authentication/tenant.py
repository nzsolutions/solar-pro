from apps.superadmin.models import (
    ALL_PERMISSION_ACTIONS,
    DEFAULT_DYNAMIC_FIELD_TYPES,
    Company,
    CompanyDynamicFormSetting,
    CompanyModuleConfig,
)
from apps.masters.models import AccessControl
from apps.employees.models import Employee
from apps.superadmin.module_registry import (
    get_module_supported_actions,
    is_legacy_core_module,
)


DYNAMIC_FORM_MENU_KEYS = {'add-form', 'all-forms', 'form-submissions'}


def get_session_company_id(request):
    """
    Returns the trusted server-side company_id from the authenticated session.
    Never trusts request.GET, request.POST, or API payload company_id.
    """
    if request.session.get('is_super_admin'):
        return None
    cid = request.session.get('company_id')
    try:
        return int(cid) if cid is not None else None
    except (TypeError, ValueError):
        return None


def get_active_company(company_id):
    """
    Returns the Company instance if it exists, is active, and is not soft-deleted.
    """
    if not company_id:
        return None
    return Company.objects.filter(id=company_id, status='active', is_deleted=False).first()


def is_company_active(company_id):
    return get_active_company(company_id) is not None


def get_company_module_configs(company_id):
    """
    Returns a mapping of menu_key -> {'is_enabled': bool, 'allowed_actions': list}
    for the given company_id.
    """
    if not company_id:
        return {}
    configs = CompanyModuleConfig.objects.filter(company_id=company_id)
    result = {}
    for cfg in configs:
        if isinstance(cfg.allowed_actions, list):
            actions = [a for a in cfg.allowed_actions if a in ALL_PERMISSION_ACTIONS]
        else:
            actions = get_module_supported_actions(cfg.menu_key)
        result[cfg.menu_key] = {
            'is_enabled': bool(cfg.is_enabled),
            'allowed_actions': actions,
        }
    return result


def is_dynamic_forms_enabled_for_company(company_id):
    if not company_id:
        return False
    setting = CompanyDynamicFormSetting.objects.filter(company_id=company_id).first()
    if setting is None:
        return True
    return bool(setting.is_enabled)


def is_module_enabled_for_company(company_id, menu_key):
    """
    Checks whether Super Admin has enabled the given module for the company.
    Newly discovered / non-core modules default to False until Super Admin enables them.
    Also enforces CompanyDynamicFormSetting.is_enabled for dynamic form modules.
    """
    if not company_id or not is_company_active(company_id):
        return False

    if menu_key in DYNAMIC_FORM_MENU_KEYS and not is_dynamic_forms_enabled_for_company(company_id):
        return False

    cfg = CompanyModuleConfig.objects.filter(company_id=company_id, menu_key=menu_key).first()
    if cfg is None:
        return is_legacy_core_module(menu_key)
    return bool(cfg.is_enabled)


def get_company_enabled_modules(company_id, all_module_keys):
    """
    Returns the list of module keys enabled for this company by Super Admin.
    """
    if not company_id or not is_company_active(company_id):
        return []

    configs = get_company_module_configs(company_id)
    df_enabled = is_dynamic_forms_enabled_for_company(company_id)

    enabled = []
    for key in all_module_keys:
        if key in DYNAMIC_FORM_MENU_KEYS and not df_enabled:
            continue
        cfg = configs.get(key)
        if cfg is None:
            if is_legacy_core_module(key):
                enabled.append(key)
        elif cfg['is_enabled']:
            enabled.append(key)
    return enabled


def get_company_module_actions(company_id, menu_key):
    """
    Returns the set of actions Super Admin allows for this company and module.
    """
    if not is_module_enabled_for_company(company_id, menu_key):
        return set()
    cfg = CompanyModuleConfig.objects.filter(company_id=company_id, menu_key=menu_key).first()
    if cfg is None:
        return set(get_module_supported_actions(menu_key)) if is_legacy_core_module(menu_key) else set()
    if isinstance(cfg.allowed_actions, list):
        return set(cfg.allowed_actions) & set(ALL_PERMISSION_ACTIONS)
    return set(get_module_supported_actions(menu_key))


def _extract_role_actions(permissions_field, company_actions):
    """
    Normalizes AccessControl.permissions JSONField into a set of action strings.
    Backward compatibility:
    - Empty dict {} or None (legacy rows that only stored menu_key) -> all company_actions.
    - Dict like {'view': True, 'create': False} -> keys with truthy values.
    - List like ['view', 'edit'] -> those items.
    """
    if not permissions_field:
        return set(company_actions)
    if isinstance(permissions_field, dict):
        if len(permissions_field) == 0:
            return set(company_actions)
        return {k for k, v in permissions_field.items() if v} & set(company_actions)
    if isinstance(permissions_field, list):
        return set(permissions_field) & set(company_actions)
    return set(company_actions)


def get_effective_employee_modules(employee, all_module_keys=None):
    """
    Returns list of menu_keys an employee can access, strictly bounded by
    Super Admin's company-level module availability AND employee's role AccessControl.
    """
    if not employee or employee.status != 'active' or not employee.role:
        return []
    if not is_company_active(employee.company_id):
        return []

    role_keys = list(
        AccessControl.objects.filter(
            company_id=employee.company_id,
            role_id=employee.role,
        ).values_list('menu_key', flat=True)
    )

    if all_module_keys is None:
        return [k for k in role_keys if is_module_enabled_for_company(employee.company_id, k)]

    company_enabled = set(get_company_enabled_modules(employee.company_id, all_module_keys))
    return [k for k in role_keys if k in company_enabled]


def get_effective_permissions(request, menu_key):
    """
    Returns the effective set of actions for the authenticated session user on menu_key.
    """
    if request.session.get('is_super_admin'):
        return set(ALL_PERMISSION_ACTIONS)

    company_id = get_session_company_id(request)
    if not company_id or not is_company_active(company_id):
        return set()

    company_actions = get_company_module_actions(company_id, menu_key)
    if not company_actions:
        return set()

    is_admin = request.session.get('is_admin')
    if is_admin == 1:
        return company_actions

    if is_admin == 0:
        user_id = request.session.get('user_id')
        employee = Employee.objects.filter(id=user_id, company_id=company_id, status='active').first()
        if not employee or not employee.role:
            return set()
        ac = AccessControl.objects.filter(
            company_id=company_id,
            role_id=employee.role,
            menu_key=menu_key,
        ).first()
        if not ac:
            return set()
        return _extract_role_actions(ac.permissions, company_actions)

    return set()


def has_module_permission(request, menu_key, action='view'):
    return action in get_effective_permissions(request, menu_key)


def has_route_permission(request, requirements):
    """
    Given [(menu_key, action), ...] for a route, returns True if at least one
    (module, action) pair is enabled and permitted for the authenticated user.
    """
    if not requirements:
        return True
    for menu_key, action in requirements:
        if action in get_effective_permissions(request, menu_key):
            return True
    return False


def get_allowed_field_types_for_company(company_id):
    if not company_id:
        return list(DEFAULT_DYNAMIC_FIELD_TYPES)
    setting = CompanyDynamicFormSetting.objects.filter(company_id=company_id).first()
    if setting and isinstance(setting.allowed_field_types, list) and setting.allowed_field_types:
        return list(setting.allowed_field_types)
    return list(DEFAULT_DYNAMIC_FIELD_TYPES)
