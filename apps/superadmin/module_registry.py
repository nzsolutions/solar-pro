import os
import re
from collections import OrderedDict
from django.conf import settings
from django.urls import get_resolver

from apps.superadmin.models import ALL_PERMISSION_ACTIONS


ACTION_LABELS = {
    'view': 'View',
    'create': 'Create',
    'edit': 'Edit',
    'delete': 'Delete',
    'export': 'Export',
    'approve': 'Approve',
    'manage': 'Manage',
}

# Single canonical definition of core module hierarchy & route assignments.
# Dynamic URL/sidebar discovery augments this at runtime so newly added modules
# or unmapped routes are automatically detected without duplicating module trees.
CORE_MODULE_CATALOG = [
    # Overview
    {
        'group': 'Overview',
        'key': 'common-dashboard',
        'label': 'Dashboard',
        'legacy_default': True,
        'routes': {
            'admin_dashboard': 'view',
            'admin_projects_json': 'view',
        },
    },
    # Master
    {
        'group': 'Master',
        'key': 'department-master',
        'label': 'Department Master',
        'legacy_default': True,
        'routes': {
            'admin_departments_index': 'view',
            'admin_departments_store': 'create',
            'admin_departments_update': 'edit',
            'admin_departments_destroy': 'delete',
        },
    },
    {
        'group': 'Master',
        'key': 'designation-master',
        'label': 'Designation Master',
        'legacy_default': True,
        'routes': {
            'admin_designations_index': 'view',
            'admin_designations_store': 'create',
            'admin_designations_update': 'edit',
            'admin_designations_destroy': 'delete',
        },
    },
    {
        'group': 'Master',
        'key': 'employee-master',
        'label': 'Employee Master',
        'legacy_default': True,
        'routes': {
            'admin_employees_index': 'view',
            'admin_employees_store': 'create',
            'admin_employees_edit': 'edit',
            'admin_employees_update': 'edit',
            'admin_employees_destroy': 'delete',
            'admin_staff_index': 'view',
            'admin_staff_store': 'create',
            'admin_staff_update': 'edit',
            'admin_staff_destroy': 'delete',
        },
    },
    {
        'group': 'Master',
        'key': 'access-control',
        'label': 'Access Control',
        'legacy_default': True,
        'routes': {
            'admin_access_control_index': 'view',
            'admin_access_control_permissions': 'view',
            'admin_access_control_save': 'manage',
        },
    },
    {
        'group': 'Master',
        'key': 'smtp-config',
        'label': 'SMTP Config',
        'legacy_default': True,
        'routes': {
            'admin_smtp_index': 'view',
            'admin_smtp_store': 'create',
            'admin_smtp_edit': 'edit',
            'admin_smtp_update': 'edit',
            'admin_smtp_destroy': 'delete',
            'admin_smtp_test': 'manage',
        },
    },
    {
        'group': 'Master',
        'key': 'expense-category-master',
        'label': 'Expense Category Master',
        'legacy_default': True,
        'routes': {
            'admin_expense_categories_index': 'view',
            'admin_expense_categories_store': 'create',
            'admin_expense_categories_update': 'edit',
            'admin_expense_categories_destroy': 'delete',
        },
    },
    {
        'group': 'Master',
        'key': 'stock-category-master',
        'label': 'Stock Category Master',
        'legacy_default': True,
        'routes': {
            'admin_stock_categories_index': 'view',
            'admin_stock_categories_store': 'create',
            'admin_stock_categories_update': 'edit',
            'admin_stock_categories_destroy': 'delete',
        },
    },
    {
        'group': 'Master',
        'key': 'site-master',
        'label': 'Site Master',
        'legacy_default': True,
        'routes': {
            'admin_sites_index': 'view',
            'admin_sites_store': 'create',
            'admin_sites_update': 'edit',
            'admin_sites_destroy': 'delete',
        },
    },
    {
        'group': 'Master',
        'key': 'document-type-master',
        'label': 'Document Type Master',
        'legacy_default': True,
        'routes': {
            'admin_document_types_index': 'view',
            'admin_document_types_store': 'create',
            'admin_document_types_update': 'edit',
            'admin_document_types_destroy': 'delete',
        },
    },
    {
        'group': 'Master',
        'key': 'attendance-master',
        'label': 'Attendance Master',
        'legacy_default': True,
        'routes': {
            'admin_attendance_master_create': 'view',
            'admin_attendance_master_store': 'manage',
        },
    },
    {
        'group': 'Master',
        'key': 'activity-master',
        'label': 'Activity Master',
        'legacy_default': True,
        'routes': {
            'admin_activities_index': 'view',
            'admin_activities_store': 'create',
            'admin_activities_update': 'edit',
            'admin_activities_toggle_status': 'edit',
            'admin_activity_form_builder': 'manage',
            'admin_activity_form_builder_standalone': 'manage',
            'admin_activity_form_builder_save': 'manage',
            'admin_activity_form_submit_test': 'manage',
            'admin_activity_form_get_json': 'view',
            'admin_activity_form_evaluate_preview': 'view',
        },
    },
    {
        'group': 'Master',
        'key': 'leave-management',
        'label': 'Leave Management',
        'legacy_default': True,
        'routes': {
            'admin_leave_management_index': 'view',
            'admin_leave_request_detail': 'view',
            'admin_leave_request_approve': 'approve',
            'admin_leave_request_reject': 'approve',
        },
    },
    {
        'group': 'Master',
        'key': 'activity-scheduling',
        'label': 'Activity Scheduling',
        'legacy_default': True,
        'routes': {
            'admin_activity_schedules_index': 'view',
            'admin_activity_schedules_store': 'create',
            'admin_activity_schedules_update': 'edit',
            'admin_activity_schedules_destroy': 'delete',
            'admin_activity_schedules_generate': 'manage',
            'admin_activity_tasks_update_status': 'edit',
            'admin_activity_schedules_calendar_events': 'view',
            'admin_reassignment_affected_tasks': 'view',
            'admin_reassignment_candidates': 'view',
            'admin_reassignment_execute': 'manage',
            'admin_reassignment_history': 'view',
        },
    },
    # Reports
    {
        'group': 'Reports',
        'key': 'project-reports',
        'label': 'Project Reports',
        'legacy_default': True,
        'routes': {
            'admin_projects_report': 'view',
            'admin_projects_report_excel': 'export',
            'admin_projects_report_pdf': 'export',
        },
    },
    {
        'group': 'Reports',
        'key': 'maintenance-reports',
        'label': 'Maintenance Reports',
        'legacy_default': True,
        'routes': {
            'admin_maintenance_report': 'view',
            'admin_maintenance_report_excel': 'export',
            'admin_maintenance_report_pdf': 'export',
        },
    },
    {
        'group': 'Reports',
        'key': 'attendance-report',
        'label': 'Attendance Report',
        'legacy_default': True,
        'routes': {
            'admin_attendance_report': 'view',
            'admin_attendance_report_excel': 'export',
            'admin_attendance_report_pdf': 'export',
        },
    },
    {
        'group': 'Reports',
        'key': 'stock-report',
        'label': 'Stock Report',
        'legacy_default': True,
        'routes': {
            'admin_stock_report': 'view',
            'admin_stock_report_excel': 'export',
            'admin_stock_report_pdf': 'export',
        },
    },
    {
        'group': 'Reports',
        'key': 'expense-report',
        'label': 'Expense Report',
        'legacy_default': True,
        'routes': {
            'admin_expense_report_index': 'view',
        },
    },
    # Operations
    {
        'group': 'Operations',
        'key': 'all-projects',
        'label': 'All Projects',
        'legacy_default': True,
        'routes': {
            'admin_projects_index': 'view',
            'admin_projects_show': 'view',
            'admin_projects_edit': 'edit',
            'admin_projects_update': 'edit',
            'admin_projects_destroy': 'delete',
            'admin_projects_documents_remove': 'delete',
            'admin_projects_stock_categories': 'view',
            'admin_projects_stock_items': 'view',
        },
    },
    {
        'group': 'Operations',
        'key': 'project-activities',
        'label': 'Project Activities',
        'legacy_default': True,
        'routes': {
            'admin_project_activities_index': 'view',
            'admin_project_activity_instance_detail': 'view',
            'admin_project_activity_review_issue': 'approve',
        },
    },
    {
        'group': 'Operations',
        'key': 'add-project',
        'label': 'Add Project',
        'legacy_default': True,
        'routes': {
            'admin_projects_create': 'create',
            'admin_projects_store': 'create',
        },
    },
    {
        'group': 'Operations',
        'key': 'maintenance-charts',
        'label': 'Maintenance Charts',
        'legacy_default': True,
        'routes': {
            'admin_maintenance_index': 'view',
        },
    },
    # Expenses
    {
        'group': 'Expenses',
        'key': 'employee-expenses',
        'label': 'Employee Expenses',
        'legacy_default': True,
        'routes': {
            'admin_employee_expenses_index': 'view',
            'admin_employee_expenses_update_status': 'approve',
        },
    },
    # Forms
    {
        'group': 'Forms',
        'key': 'add-form',
        'label': 'Add Form',
        'legacy_default': True,
        'routes': {
            'admin_forms_create': 'create',
            'admin_forms_store': 'create',
        },
    },
    {
        'group': 'Forms',
        'key': 'all-forms',
        'label': 'All Forms',
        'legacy_default': True,
        'routes': {
            'admin_forms_index': 'view',
            'admin_forms_show': 'view',
            'admin_forms_edit': 'edit',
            'admin_forms_update': 'edit',
            'admin_forms_destroy': 'delete',
        },
    },
    {
        'group': 'Forms',
        'key': 'form-submissions',
        'label': 'Form Submissions',
        'legacy_default': True,
        'routes': {
            'admin_form_submissions_index': 'view',
            'admin_form_submissions_edit': 'edit',
            'admin_form_submissions_update': 'edit',
        },
    },
    {
        'group': 'Forms',
        'key': 'dashboard-config',
        'label': 'Dashboard Config',
        'legacy_default': True,
        'routes': {
            'admin_dashboard_config': 'manage',
            'admin_dashboard_config_save': 'manage',
            'admin_dashboard_fields': 'view',
            'admin_dashboard_section_store': 'manage',
            'admin_dashboard_section_delete': 'manage',
            'admin_dashboard_config_backup': 'manage',
            'admin_dashboard_config_backup_save': 'manage',
            'admin_dashboard_config_backup_section_store': 'manage',
            'admin_dashboard_config_backup_section_delete': 'manage',
            'admin_dashboard_config_backup_section_delete_alt': 'manage',
            'admin_dashboard_config_backup_fields': 'view',
        },
    },
    {
        'group': 'Forms',
        'key': 'dynamic-dashboard',
        'label': 'Dynamic Dashboard',
        'legacy_default': True,
        'routes': {
            'admin_dynamic_dashboard': 'view',
            'admin_dynamic_dashboard_backup': 'view',
            'admin_dashboard_backup_legacy': 'view',
        },
    },
    # Stock
    {
        'group': 'Stock',
        'key': 'stock-dashboard',
        'label': 'Stock Dashboard',
        'legacy_default': True,
        'routes': {
            'admin_stock_dashboard': 'view',
        },
    },
    {
        'group': 'Stock',
        'key': 'opening-stock',
        'label': 'Opening Stock',
        'legacy_default': True,
        'routes': {
            'admin_stock_opening_create': 'create',
            'admin_stock_opening_store': 'create',
            'admin_grn_create': 'create',
            'admin_grn_store': 'create',
        },
    },
    {
        'group': 'Stock',
        'key': 'assign-stock',
        'label': 'Assign Stock',
        'legacy_default': True,
        'routes': {
            'admin_stock_assign_index': 'view',
            'admin_stock_assign_store': 'create',
        },
    },
]

# Non-module infrastructure / auth / public / superadmin routes ignored during unmapped detection
EXCLUDED_URL_NAMES = {
    'root_redirect',
    'protected_media_serve',
    'admin_login',
    'admin_login_submit',
    'admin_logout',
    'employee_logout',
    'admin_settings_account',
    'employee_dashboard',
}


def infer_action_for_route(url_name, pattern='', callback=None):
    """Infers the logical permission action from URL name and view metadata."""
    name_low = (url_name or '').lower()
    if any(tok in name_low for tok in ('_export', '_excel', '_pdf')):
        return 'export'
    if any(tok in name_low for tok in ('approve', 'reject', 'review', 'update_status')):
        return 'approve'
    if any(tok in name_low for tok in ('destroy', 'delete', 'remove')):
        return 'delete'
    if any(tok in name_low for tok in ('create', 'store', '_add', 'generate', 'assign_store')):
        return 'create'
    if any(tok in name_low for tok in ('edit', 'update', 'toggle')):
        return 'edit'
    if any(tok in name_low for tok in ('config', 'builder', 'save', 'execute', 'test', 'section_')):
        return 'manage'
    return 'view'


def _walk_url_patterns(patterns, prefix=''):
    discovered = []
    for entry in patterns:
        if hasattr(entry, 'url_patterns'):
            discovered.extend(_walk_url_patterns(entry.url_patterns, prefix + str(entry.pattern)))
        else:
            name = getattr(entry, 'name', None)
            full_path = prefix + str(entry.pattern)
            if not name:
                continue
            if (
                name.startswith('superadmin_')
                or name.startswith('api_')
                or full_path.startswith('django-admin/')
                or full_path.startswith('superadmin/')
                or full_path.startswith('api/')
                or name in EXCLUDED_URL_NAMES
            ):
                continue
            callback = getattr(entry, 'callback', None)
            module_path = getattr(callback, '__module__', '') if callback else ''
            if module_path.startswith('django.'):
                continue
            discovered.append({
                'url_name': name,
                'path': '/' + full_path.lstrip('/'),
                'app': module_path.split('.')[1] if module_path.startswith('apps.') else module_path,
                'view': getattr(callback, '__name__', '') if callback else '',
            })
    return discovered


def _extract_sidebar_module_keys():
    """Extracts module keys referenced in templates/layouts/sidebar.html."""
    sidebar_path = os.path.join(settings.BASE_DIR, 'templates', 'layouts', 'sidebar.html')
    keys = []
    if not os.path.exists(sidebar_path):
        return keys
    try:
        with open(sidebar_path, 'r', encoding='utf-8') as f:
            content = f.read()
        for m in re.findall(r"can_see:['\"]([a-zA-Z0-9_-]+)['\"]", content):
            if m not in keys:
                keys.append(m)
        for group_csv in re.findall(r"has_any:['\"]([^'\"]+)['\"]", content):
            for item in group_csv.split(','):
                item = item.strip()
                if item and item not in keys:
                    keys.append(item)
    except OSError:
        pass
    return keys


def _humanize_slug(slug_val):
    return ' '.join(part.capitalize() for part in re.split(r'[-_]+', str(slug_val or '')) if part)


def _derive_discovered_module_key(route_info):
    """Derives a stable module key for an unmapped URL route based on prefix/app."""
    url_name = route_info['url_name']
    clean = re.sub(r'^admin_', '', url_name)
    # Strip trailing CRUD suffix to group index/excel/create under one module key
    clean = re.sub(r'(_index|_show|_create|_store|_edit|_update|_destroy|_excel|_pdf|_json|_detail)$', '', clean)
    clean = clean.replace('_', '-')
    return clean or url_name.replace('_', '-')


def discover_module_registry():
    """
    Dynamically discovers the full module hierarchy, endpoints, and supported actions
    by combining CORE_MODULE_CATALOG with live Django URL resolver patterns and sidebar keys.

    Returns a dictionary containing:
    - 'tree': OrderedDict[group_name -> OrderedDict[module_key -> label]]
    - 'modules': dict[module_key -> module metadata dict]
    - 'route_to_modules': dict[url_name -> list[(module_key, action)]]
    - 'newly_discovered': list[module_key]
    - 'unmapped_routes': list[dict]
    """
    live_routes = _walk_url_patterns(get_resolver().url_patterns)
    live_routes_by_name = {r['url_name']: r for r in live_routes}

    modules = OrderedDict()
    route_to_modules = {}

    for entry in CORE_MODULE_CATALOG:
        key = entry['key']
        routes_meta = []
        supported_actions_set = set()
        for rname, action in entry['routes'].items():
            live = live_routes_by_name.get(rname)
            path = live['path'] if live else None
            routes_meta.append({
                'url_name': rname,
                'path': path or '(unregistered)',
                'action': action,
                'registered': live is not None,
            })
            supported_actions_set.add(action)
            route_to_modules.setdefault(rname, []).append((key, action))

        supported_actions = [a for a in ALL_PERMISSION_ACTIONS if a in supported_actions_set]
        if not supported_actions:
            supported_actions = ['view']

        modules[key] = {
            'key': key,
            'group': entry['group'],
            'label': entry['label'],
            'legacy_default': bool(entry.get('legacy_default', True)),
            'is_newly_discovered': False,
            'routes': routes_meta,
            'supported_actions': supported_actions,
        }

    # 1. Discover any sidebar keys missing from CORE_MODULE_CATALOG
    sidebar_keys = _extract_sidebar_module_keys()
    newly_discovered = []
    for skey in sidebar_keys:
        if skey not in modules:
            modules[skey] = {
                'key': skey,
                'group': 'Discovered Modules',
                'label': _humanize_slug(skey),
                'legacy_default': False,
                'is_newly_discovered': True,
                'routes': [],
                'supported_actions': ['view'],
            }
            newly_discovered.append(skey)

    # 2. Discover any tenant Django URLs not mapped in CORE_MODULE_CATALOG
    unmapped_routes = []
    for route in live_routes:
        rname = route['url_name']
        if rname in route_to_modules:
            continue
        unmapped_routes.append(route)
        dkey = _derive_discovered_module_key(route)
        action = infer_action_for_route(rname, route['path'])
        if dkey not in modules:
            modules[dkey] = {
                'key': dkey,
                'group': 'Discovered Modules',
                'label': _humanize_slug(dkey),
                'legacy_default': False,
                'is_newly_discovered': True,
                'routes': [],
                'supported_actions': [],
            }
            newly_discovered.append(dkey)

        modules[dkey]['routes'].append({
            'url_name': rname,
            'path': route['path'],
            'action': action,
            'registered': True,
        })
        if action not in modules[dkey]['supported_actions']:
            modules[dkey]['supported_actions'].append(action)
        modules[dkey]['supported_actions'] = [
            a for a in ALL_PERMISSION_ACTIONS if a in set(modules[dkey]['supported_actions'])
        ]
        route_to_modules.setdefault(rname, []).append((dkey, action))

    tree = OrderedDict()
    for mod in modules.values():
        grp = tree.setdefault(mod['group'], OrderedDict())
        grp[mod['key']] = mod['label']

    return {
        'tree': tree,
        'modules': modules,
        'route_to_modules': route_to_modules,
        'newly_discovered': newly_discovered,
        'unmapped_routes': unmapped_routes,
    }


def get_core_module_tree():
    """Returns OrderedDict[group -> OrderedDict[key -> label]] from CORE_MODULE_CATALOG without calling URL resolver."""
    tree = OrderedDict()
    for entry in CORE_MODULE_CATALOG:
        grp = tree.setdefault(entry['group'], OrderedDict())
        grp[entry['key']] = entry['label']
    return tree


def get_core_route_mapping():
    """Returns dict[menu_key -> list[url_name]] from CORE_MODULE_CATALOG safely at import time."""
    return {entry['key']: list(entry['routes'].keys()) for entry in CORE_MODULE_CATALOG}


_CORE_LEGACY_KEYS = {entry['key'] for entry in CORE_MODULE_CATALOG if entry.get('legacy_default', True)}
_CORE_SUPPORTED_ACTIONS = {
    entry['key']: [a for a in ALL_PERMISSION_ACTIONS if a in set(entry['routes'].values())] or ['view']
    for entry in CORE_MODULE_CATALOG
}


def get_module_tree(include_discovered=False):
    """Returns OrderedDict[group -> OrderedDict[key -> label]] for Access Control UI."""
    if not include_discovered:
        return get_core_module_tree()
    reg = discover_module_registry()
    return reg['tree']


def get_all_module_keys(include_discovered=True):
    if not include_discovered:
        return [entry['key'] for entry in CORE_MODULE_CATALOG]
    reg = discover_module_registry()
    return list(reg['modules'].keys())


def is_legacy_core_module(menu_key):
    return menu_key in _CORE_LEGACY_KEYS


def get_module_supported_actions(menu_key):
    if menu_key in _CORE_SUPPORTED_ACTIONS:
        return list(_CORE_SUPPORTED_ACTIONS[menu_key])
    reg = discover_module_registry()
    mod = reg['modules'].get(menu_key)
    if mod:
        return list(mod.get('supported_actions') or ['view'])
    return list(ALL_PERMISSION_ACTIONS)


def get_route_requirements(url_name):
    """Returns list of (module_key, required_action) tuples that cover url_name."""
    reg = discover_module_registry()
    return reg['route_to_modules'].get(url_name, [])
