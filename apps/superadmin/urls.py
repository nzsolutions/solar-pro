from django.urls import path
from apps.superadmin import views

urlpatterns = [
    # Auth
    path('superadmin/login', views.superadmin_login_view, name='superadmin_login'),
    path('superadmin/logout', views.superadmin_logout_view, name='superadmin_logout'),

    # Dashboard
    path('superadmin/dashboard', views.superadmin_dashboard, name='superadmin_dashboard'),

    # Company Management
    path('superadmin/companies', views.company_list, name='superadmin_companies'),
    path('superadmin/companies/create', views.company_create, name='superadmin_company_create'),
    path('superadmin/companies/<int:company_id>', views.company_detail, name='superadmin_company_detail'),
    path('superadmin/companies/<int:company_id>/edit', views.company_edit, name='superadmin_company_edit'),
    path('superadmin/companies/<int:company_id>/toggle-status', views.company_toggle_status, name='superadmin_company_toggle_status'),

    # Company Admin Management
    path('superadmin/company-admins', views.company_admin_list, name='superadmin_company_admins'),
    path('superadmin/company-admins/create', views.company_admin_create, name='superadmin_company_admin_create'),
    path('superadmin/company-admins/<int:admin_id>/edit', views.company_admin_edit, name='superadmin_company_admin_edit'),
    path('superadmin/company-admins/<int:admin_id>/toggle-status', views.company_admin_toggle_status, name='superadmin_company_admin_toggle_status'),

    # Access Control Management
    path('superadmin/access-control', views.access_control_manage, name='superadmin_access_control'),
    path('superadmin/access-control/save', views.access_control_save, name='superadmin_access_control_save'),
    path('superadmin/access-control/restore-defaults', views.access_control_restore_defaults, name='superadmin_access_control_restore_defaults'),

    # Dynamic Forms & Global Templates Management
    path('superadmin/dynamic-forms', views.dynamic_forms_manage, name='superadmin_dynamic_forms'),
    path('superadmin/dynamic-forms/company-config/save', views.company_dynamic_form_config_save, name='superadmin_company_df_config_save'),
    path('superadmin/dynamic-forms/templates/create', views.global_template_create, name='superadmin_global_template_create'),
    path('superadmin/dynamic-forms/templates/<int:template_id>/edit', views.global_template_edit, name='superadmin_global_template_edit'),
    path('superadmin/dynamic-forms/templates/<int:template_id>/assign', views.global_template_assign, name='superadmin_global_template_assign'),
    path('superadmin/dynamic-forms/company-form/<int:form_id>/view', views.company_form_inspect, name='superadmin_company_form_inspect'),

    # Company Configuration Overview
    path('superadmin/configuration', views.company_configuration_overview, name='superadmin_company_configuration'),
]
