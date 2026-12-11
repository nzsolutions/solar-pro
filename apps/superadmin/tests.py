import json
from datetime import date, timedelta
from decimal import Decimal
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from apps.authentication.hashers import LaravelBcryptPasswordHasher
from apps.authentication.models import AdminUser
from apps.authentication.tenant import (
    get_allowed_field_types_for_company,
    get_company_module_actions,
    is_dynamic_forms_enabled_for_company,
    is_module_enabled_for_company,
)
from apps.dynamic_forms.models import DynamicForm, FormSubmission
from apps.employees.models import Employee
from apps.expenses.models import Expense, ExpenseCategory
from apps.inventory.models import AssignedStock, OpeningStock, StockCategory
from apps.masters.models import (
    AccessControl,
    ActivityMaster,
    DepartmentMaster,
    DesignationMaster,
    DocumentTypeMaster,
    LeaveRequest,
    SMTPConfiguration,
    SiteMaster,
)
from apps.operations.models import Project
from apps.superadmin.models import (
    ALL_PERMISSION_ACTIONS,
    Company,
    CompanyDynamicFormSetting,
    CompanyModuleConfig,
    GlobalFormTemplate,
)
from apps.superadmin.module_registry import discover_module_registry


hasher = LaravelBcryptPasswordHasher()


class MultiTenantSuperAdminTestCase(TestCase):
    def setUp(self):
        self.super_admin = AdminUser.objects.create(
            name='System Super Admin',
            email='superadmin@solar.com',
            password=hasher.encode('SuperSecret123!'),
            company_id=None,
            is_admin=1,
            is_super_admin=True,
            status='active',
        )

        self.company_a = Company.objects.create(
            name='Alpha Solar Co',
            code='alpha-solar',
            email='contact@alphasolar.com',
            status='active',
        )
        self.company_b = Company.objects.create(
            name='Beta Energy Ltd',
            code='beta-energy',
            email='contact@betaenergy.com',
            status='active',
        )

        self.admin_a = AdminUser.objects.create(
            name='Alpha Admin',
            email='admin@alphasolar.com',
            password=hasher.encode('AlphaPass123!'),
            company_id=self.company_a.id,
            is_admin=1,
            is_super_admin=False,
            status='active',
        )
        self.admin_b = AdminUser.objects.create(
            name='Beta Admin',
            email='admin@betaenergy.com',
            password=hasher.encode('BetaPass123!'),
            company_id=self.company_b.id,
            is_admin=1,
            is_super_admin=False,
            status='active',
        )

        # Masters & data for Company A
        self.dept_a = DepartmentMaster.objects.create(company_id=self.company_a.id, department_name='Ops A')
        self.desig_a = DesignationMaster.objects.create(
            company_id=self.company_a.id, department_id=self.dept_a.id, designation_name='Technician A'
        )
        self.site_a = SiteMaster.objects.create(
            company_id=self.company_a.id, site_name='Alpha Site', site_address='Pune', latitude=18.5, longitude=73.8
        )
        self.emp_a = Employee.objects.create(
            company_id=self.company_a.id,
            name='Alice Worker',
            role=self.desig_a.id,
            app_username='alice_a',
            app_password=hasher.encode('Pass123!'),
            joining_date=date(2026, 1, 1),
            status='active',
        )
        self.proj_a = Project.objects.create(
            company_id=self.company_a.id,
            project_name='Alpha Plant 1',
            client_name='Alpha Client',
            site_id=self.site_a.id,
            site_manager=self.emp_a.id,
            field_staff=[self.emp_a.id],
            status='in_progress',
        )
        self.form_a = DynamicForm.objects.create(
            company_id=self.company_a.id,
            form_name='Alpha Inspection Form',
            project_ids=[self.proj_a.id],
            form_schema={
                'columns': ['Observation'],
                'sections': [{'name': 'PV', 'rows': [{'id': 'cp1', 'name': 'Cleaned', 'type': 'ok_nok', 'unit': 'OK/NOK'}]}],
            },
            is_active=1,
        )
        self.sub_a = FormSubmission.objects.create(
            company_id=self.company_a.id,
            form_id=self.form_a.id,
            form_version=1,
            form_schema_snapshot=self.form_a.form_schema,
            project_id=self.proj_a.id,
            emp_id=self.emp_a.id,
            submission_data={'Observation': 'OK'},
        )
        self.stock_cat_a = StockCategory.objects.create(company_id=self.company_a.id, category_name='Panels A')
        self.stock_a = OpeningStock.objects.create(
            company_id=self.company_a.id, item_name='Mono Panel A', category=self.stock_cat_a.id, unit='Nos', quantity=Decimal('50'), rate=Decimal('1000')
        )
        self.exp_cat_a = ExpenseCategory.objects.create(company_id=self.company_a.id, category_name='Travel A')
        self.exp_a = Expense.objects.create(
            company_id=self.company_a.id, employee_id=self.emp_a.id, category_id=self.exp_cat_a.id, amount=Decimal('500'), date=date(2026, 5, 1), status='pending'
        )
        self.leave_a = LeaveRequest.objects.create(
            company_id=self.company_a.id,
            employee=self.emp_a,
            project=self.proj_a,
            leave_type='Casual Leave',
            start_date=date(2026, 6, 1),
            end_date=date(2026, 6, 2),
            days_count=Decimal('2.0'),
            reason='Personal',
            status='pending',
        )
        self.activity_a = ActivityMaster.objects.create(
            company_id=self.company_a.id, activity_title='Alpha Cleaning', default_frequency='Daily', status='active'
        )
        self.smtp_a = SMTPConfiguration.objects.create(
            company_id=self.company_a.id, config_name='Alpha SMTP', smtp_host='smtp.alpha.local', from_email='noreply@alpha.local'
        )

        # Masters & employee for Company B
        self.dept_b = DepartmentMaster.objects.create(company_id=self.company_b.id, department_name='Ops B')
        self.desig_b = DesignationMaster.objects.create(
            company_id=self.company_b.id, department_id=self.dept_b.id, designation_name='Technician B'
        )
        self.emp_b = Employee.objects.create(
            company_id=self.company_b.id,
            name='Bob Worker',
            role=self.desig_b.id,
            app_username='bob_b',
            app_password=hasher.encode('Pass123!'),
            joining_date=date(2026, 1, 1),
            status='active',
        )

    def _login_superadmin(self):
        c = Client()
        resp = c.post(reverse('superadmin_login'), {'email': 'superadmin@solar.com', 'password': 'SuperSecret123!'})
        self.assertEqual(resp.status_code, 302)
        return c

    def _login_admin(self, email, password):
        c = Client()
        resp = c.post(reverse('admin_login'), {'email': email, 'password': password})
        self.assertEqual(resp.status_code, 302)
        return c

    # ------------------------------------------------------------
    # 1. SUPER ADMIN & COMPANY ADMIN AUTHENTICATION / ISOLATION
    # ------------------------------------------------------------
    def test_superadmin_and_company_admin_session_separation(self):
        sa = self._login_superadmin()
        self.assertEqual(sa.get(reverse('superadmin_dashboard')).status_code, 200)
        # Super Admin cannot open company-scoped views directly (redirected to superadmin_dashboard)
        resp = sa.get(reverse('admin_projects_index'))
        self.assertEqual(resp.status_code, 302)

        # Super Admin cannot log into Company Admin portal
        c = Client()
        c.post(reverse('admin_login'), {'email': 'superadmin@solar.com', 'password': 'SuperSecret123!'})
        self.assertIsNone(c.session.get('user_id'))

        # Company Admin cannot access Super Admin portal
        ca = self._login_admin('admin@alphasolar.com', 'AlphaPass123!')
        self.assertEqual(ca.get(reverse('superadmin_dashboard')).status_code, 302)
        self.assertEqual(ca.get(reverse('superadmin_access_control')).status_code, 302)

    def test_inactive_company_or_admin_blocked(self):
        self.company_b.status = 'inactive'
        self.company_b.save()

        c = Client()
        c.post(reverse('admin_login'), {'email': 'admin@betaenergy.com', 'password': 'BetaPass123!'})
        self.assertIsNone(c.session.get('user_id'))

        # Mobile API login must also block inactive company
        api_resp = c.post(reverse('api_login'), {'username': 'bob_b', 'password': 'Pass123!'})
        self.assertEqual(api_resp.status_code, 403)

    # ------------------------------------------------------------
    # 2. COMPANY CREATION & NO DUPLICATE LOGIN ACCOUNTS
    # ------------------------------------------------------------
    def test_company_creation_creates_single_admin_and_prevents_duplicates(self):
        sa = self._login_superadmin()
        self.assertEqual(sa.get(reverse('superadmin_company_create')).status_code, 200)
        initial_companies = Company.objects.count()
        initial_admins = AdminUser.objects.count()

        # Partial admin fields -> atomic reject without creating Company
        bad_resp = sa.post(reverse('superadmin_company_create'), {
            'name': 'Gamma Power',
            'code': 'gamma-power',
            'email': 'info@gamma.com',
            'admin_email': 'admin@gamma.com',
            'admin_password': '',
        })
        self.assertEqual(bad_resp.status_code, 200)
        self.assertEqual(Company.objects.count(), initial_companies)
        self.assertEqual(AdminUser.objects.count(), initial_admins)

        # Valid creation -> 1 company + 1 admin account (company contact email != login)
        ok_resp = sa.post(reverse('superadmin_company_create'), {
            'name': 'Gamma Power',
            'code': 'gamma-power',
            'email': 'info@gamma.com',
            'admin_name': 'Gamma Admin',
            'admin_email': 'Admin@Gamma.com',
            'admin_password': 'GammaPass123!',
            'status': 'active',
        })
        self.assertEqual(ok_resp.status_code, 302)
        self.assertEqual(Company.objects.count(), initial_companies + 1)
        self.assertEqual(AdminUser.objects.count(), initial_admins + 1)
        gamma = Company.objects.get(code='gamma-power')
        admins = AdminUser.objects.filter(company_id=gamma.id)
        self.assertEqual(admins.count(), 1)
        self.assertEqual(admins.first().email, 'admin@gamma.com')
        self.assertFalse(admins.first().is_super_admin)

        # Case-insensitive duplicate admin email rejected
        dup_resp = sa.post(reverse('superadmin_company_admin_create'), {
            'company_id': gamma.id,
            'name': 'Duplicate',
            'email': 'ADMIN@GAMMA.COM',
            'password': 'OtherPass123!',
            'status': 'active',
        })
        self.assertEqual(dup_resp.status_code, 200)
        self.assertEqual(AdminUser.objects.filter(company_id=gamma.id).count(), 1)

        # Case-insensitive login works with normalized email
        gamma_client = self._login_admin('ADMIN@gamma.com', 'GammaPass123!')
        self.assertEqual(gamma_client.session.get('company_id'), gamma.id)

    # ------------------------------------------------------------
    # 3. ACCESS CONTROL & AUTOMATIC MODULE DISCOVERY
    # ------------------------------------------------------------
    def test_access_control_renders_saves_and_enforces_actions(self):
        sa = self._login_superadmin()
        page_resp = sa.get(f"{reverse('superadmin_access_control')}?company_id={self.company_b.id}")
        self.assertEqual(page_resp.status_code, 200)
        self.assertContains(page_resp, 'Company Access Control')

        reg = discover_module_registry()
        self.assertIn('all-projects', reg['modules'])
        self.assertIn('project-activities', reg['modules'])
        # Unmapped routes (like leads-report) are auto-discovered & disabled by default
        self.assertTrue(len(reg['newly_discovered']) >= 1)
        for dm_key in reg['newly_discovered']:
            self.assertFalse(is_module_enabled_for_company(self.company_b.id, dm_key))

        # Configure Company B: disable 'department-master', restrict 'all-projects' to 'view' ONLY
        payload = {
            'company_id': self.company_b.id,
            'modules': {
                'department-master': {'is_enabled': False, 'allowed_actions': []},
                'all-projects': {'is_enabled': True, 'allowed_actions': ['view']},
            },
        }
        save_resp = sa.post(
            reverse('superadmin_access_control_save'),
            data=json.dumps(payload),
            content_type='application/json',
        )
        self.assertEqual(save_resp.status_code, 200)
        self.assertFalse(is_module_enabled_for_company(self.company_b.id, 'department-master'))
        self.assertEqual(get_company_module_actions(self.company_b.id, 'all-projects'), {'view'})

        # Verify backend security for Company B Admin
        cb = self._login_admin('admin@betaenergy.com', 'BetaPass123!')
        # Disabled module denied
        self.assertEqual(cb.get(reverse('admin_departments_index')).status_code, 403)
        # Enabled module 'view' allowed, 'edit'/'delete' denied!
        self.assertEqual(cb.get(reverse('admin_projects_index')).status_code, 200)
        proj_b = Project.objects.create(
            company_id=self.company_b.id, project_name='Beta P', client_name='Beta C', site_id=1, status='planning'
        )
        self.assertEqual(cb.get(reverse('admin_projects_edit', args=[proj_b.id])).status_code, 403)
        self.assertEqual(cb.post(reverse('admin_projects_destroy', args=[proj_b.id])).status_code, 403)

        # Company A remains completely unaffected
        ca = self._login_admin('admin@alphasolar.com', 'AlphaPass123!')
        self.assertEqual(ca.get(reverse('admin_departments_index')).status_code, 200)

        # Restore defaults keeps newly discovered modules disabled (safe default)
        rest_resp = sa.post(
            reverse('superadmin_access_control_restore_defaults'),
            data=json.dumps({'company_id': self.company_b.id}),
            content_type='application/json',
        )
        self.assertEqual(rest_resp.status_code, 200)
        self.assertTrue(is_module_enabled_for_company(self.company_b.id, 'department-master'))
        for dm_key in reg['newly_discovered']:
            self.assertFalse(is_module_enabled_for_company(self.company_b.id, dm_key))

    # ------------------------------------------------------------
    # 4. SUPER ADMIN DYNAMIC FORMS, TEMPLATES & FIELD RESTRICTIONS
    # ------------------------------------------------------------
    def test_superadmin_dynamic_forms_templates_and_enforcement(self):
        sa = self._login_superadmin()
        self.assertEqual(sa.get(reverse('superadmin_dynamic_forms')).status_code, 200)
        self.assertEqual(sa.get(reverse('superadmin_company_configuration')).status_code, 200)

        # Create Global Template
        schema = {'columns': ['Block 1'], 'sections': [{'name': 'Sec', 'rows': [{'id': 'r1', 'name': 'Voltage', 'type': 'number', 'unit': 'V'}]}]}
        self.assertEqual(sa.get(reverse('superadmin_global_template_create')).status_code, 200)
        sa.post(reverse('superadmin_global_template_create'), {
            'name': 'Global Solar Audit',
            'description': 'Standard audit',
            'form_schema': json.dumps(schema),
            'is_active': '1',
        })
        tpl = GlobalFormTemplate.objects.get(name='Global Solar Audit')
        self.assertEqual(tpl.version, 1)

        # Assign to Company A & B (twice to confirm NO duplicate created)
        assign_url = reverse('superadmin_global_template_assign', args=[tpl.id])
        self.assertEqual(sa.get(assign_url).status_code, 200)
        sa.post(assign_url, {'company_ids': [self.company_a.id, self.company_b.id]})
        sa.post(assign_url, {'company_ids': [self.company_a.id]})  # Re-assign must skip!
        self.assertEqual(DynamicForm.objects.filter(company_id=self.company_a.id, source_template_id=tpl.id).count(), 1)
        self.assertEqual(DynamicForm.objects.filter(company_id=self.company_b.id, source_template_id=tpl.id).count(), 1)

        # Edit template -> bumps version, does NOT overwrite existing company forms
        form_a_copy = DynamicForm.objects.get(company_id=self.company_a.id, source_template_id=tpl.id)
        sa.post(reverse('superadmin_global_template_edit', args=[tpl.id]), {
            'name': 'Global Solar Audit v2',
            'description': 'Updated desc',
            'form_schema': json.dumps({'columns': ['Changed'], 'sections': []}),
            'is_active': '1',
        })
        tpl.refresh_from_db()
        form_a_copy.refresh_from_db()
        self.assertEqual(tpl.version, 2)
        self.assertEqual(form_a_copy.form_name, 'Global Solar Audit')
        self.assertEqual(sa.get(reverse('superadmin_company_form_inspect', args=[form_a_copy.id])).status_code, 200)

        # Restrict Company B allowed field types (exclude 'number')
        sa.post(reverse('superadmin_company_df_config_save'), {
            'company_id': self.company_b.id,
            'is_enabled': '1',
            'allowed_field_types': ['text', 'select'],
        })
        self.assertEqual(get_allowed_field_types_for_company(self.company_b.id), ['text', 'select'])

        cb = self._login_admin('admin@betaenergy.com', 'BetaPass123!')
        before_count = DynamicForm.objects.filter(company_id=self.company_b.id).count()
        cb.post(reverse('admin_forms_store'), {
            'form_name': 'Blocked Number Form',
            'form_schema': json.dumps({'columns': ['Val'], 'sections': [{'name': 'S', 'rows': [{'name': 'Temp', 'type': 'number'}]}]}),
        })
        self.assertEqual(DynamicForm.objects.filter(company_id=self.company_b.id).count(), before_count)

        # Disabling Dynamic Forms for Company B blocks both web & mobile API
        sa.post(reverse('superadmin_company_df_config_save'), {
            'company_id': self.company_b.id,
            'is_enabled': '0',
            'allowed_field_types': ['text'],
        })
        self.assertFalse(is_dynamic_forms_enabled_for_company(self.company_b.id))
        self.assertEqual(cb.get(reverse('admin_forms_index')).status_code, 403)
        api_df_resp = cb.get(f"{reverse('api_get_dynamic_forms')}?emp_id={self.emp_b.id}")
        self.assertEqual(api_df_resp.status_code, 403)

    # ------------------------------------------------------------
    # 5. STRICT MULTI-TENANT DATA ISOLATION (CROSS-COMPANY IDOR)
    # ------------------------------------------------------------
    def test_cross_company_idor_blocked_everywhere(self):
        cb = self._login_admin('admin@betaenergy.com', 'BetaPass123!')

        # Direct URL access to Company A's records by Company B Admin must return 404
        self.assertEqual(cb.post(reverse('admin_departments_update', args=[self.dept_a.id]), {'department_name': 'Hacked'}).status_code, 404)
        self.assertEqual(cb.post(reverse('admin_designations_destroy', args=[self.desig_a.id])).status_code, 404)
        self.assertEqual(cb.get(reverse('admin_employees_edit', args=[self.emp_a.id])).status_code, 404)
        self.assertEqual(cb.get(reverse('admin_projects_show', args=[self.proj_a.id])).status_code, 404)
        self.assertEqual(cb.get(reverse('admin_projects_edit', args=[self.proj_a.id])).status_code, 404)
        self.assertEqual(cb.post(reverse('admin_projects_destroy', args=[self.proj_a.id])).status_code, 404)
        self.assertEqual(cb.get(reverse('admin_forms_show', args=[self.form_a.id])).status_code, 404)
        self.assertEqual(cb.get(reverse('admin_form_submissions_edit', args=[self.sub_a.id])).status_code, 404)
        self.assertEqual(cb.post(reverse('admin_stock_categories_destroy', args=[self.stock_cat_a.id])).status_code, 404)
        self.assertEqual(cb.post(reverse('admin_expense_categories_destroy', args=[self.exp_cat_a.id])).status_code, 404)
        self.assertEqual(cb.post(reverse('admin_employee_expenses_update_status', args=[self.exp_a.id]), {'status': 'approved'}).status_code, 404)
        self.assertEqual(cb.get(reverse('admin_leave_request_detail', args=[self.leave_a.id])).status_code, 404)
        self.assertEqual(cb.post(reverse('admin_leave_request_approve', args=[self.leave_a.id])).status_code, 404)
        self.assertEqual(cb.get(reverse('admin_activity_form_builder', args=[self.activity_a.id])).status_code, 404)
        self.assertEqual(cb.get(reverse('admin_smtp_edit', args=[self.smtp_a.id])).status_code, 404)

        # Dashboard & listing pages for Company B must not leak Company A names
        proj_list = cb.get(reverse('admin_projects_index'))
        self.assertEqual(proj_list.status_code, 200)
        self.assertNotContains(proj_list, 'Alpha Plant 1')

        emp_list = cb.get(reverse('admin_employees_index'))
        self.assertEqual(emp_list.status_code, 200)
        self.assertNotContains(emp_list, 'Alice Worker')

        proj_rep = cb.get(reverse('admin_projects_report'))
        self.assertEqual(proj_rep.status_code, 200)
        self.assertNotContains(proj_rep, 'Alpha Client')

        # Company B's employee cannot submit Company A's DynamicForm via Mobile API
        c_mob = Client()
        mob_sub = c_mob.post(reverse('api_submit_form'), data=json.dumps({
            'emp_id': self.emp_b.id,
            'form_id': self.form_a.id,
            'submission_data': {'Observation': 'OK'},
        }), content_type='application/json')
        self.assertEqual(mob_sub.status_code, 403)
