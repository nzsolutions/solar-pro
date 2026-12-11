import json
import os
import shutil
import tempfile
from datetime import date, timedelta
from unittest.mock import patch
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from apps.authentication.models import AdminUser
from apps.dynamic_forms.models import DynamicForm, FormSubmission
from apps.employees.models import Employee
from apps.masters.models import (
    ActivityMaster,
    ActivityFormConfiguration,
    ActivityFormPhotoSetting,
    SiteMaster,
)
from apps.operations.activity_service import ProjectActivityService
from apps.operations.models import (
    Project,
    ProjectActivity,
    ProjectActivityInstance,
    ProjectActivityPhoto,
)


class ProjectWizardActivityAssignmentTests(TestCase):
    def setUp(self):
        AdminUser.objects.get_or_create(
            id=1,
            defaults={'name': 'Admin', 'email': 'admin@solarpro.local', 'password': 'pwd', 'company_id': 1, 'is_admin': 1, 'is_super_admin': False, 'status': 'active'},
        )
        self.client = Client()
        session = self.client.session
        session['user_id'] = 1
        session['is_admin'] = 1
        session['company_id'] = 1
        session['name'] = 'Admin'
        session.save()

        self.site = SiteMaster.objects.create(
            site_name='Test Solar Site',
            site_address='100 Solar Way',
            company_id=1,
        )

        self.emp_manager = Employee.objects.create(
            name='Amit Patel',
            app_username='amit.test',
            app_password='pwd',
            email='amit.test@solarpro.local',
            company_id=1,
            status='active',
        )
        self.emp_staff_1 = Employee.objects.create(
            name='Rahul Sharma',
            app_username='rahul.test',
            app_password='pwd',
            email='rahul.test@solarpro.local',
            company_id=1,
            status='active',
        )
        self.emp_staff_2 = Employee.objects.create(
            name='Poonam Deore',
            app_username='poonam.test',
            app_password='pwd',
            email='poonam.test@solarpro.local',
            company_id=1,
            status='active',
        )
        self.emp_outside = Employee.objects.create(
            name='Outside Employee',
            app_username='outside.test',
            app_password='pwd',
            email='outside.test@solarpro.local',
            company_id=1,
            status='active',
        )

        self.form_1 = DynamicForm.objects.create(
            company_id=1,
            form_name='Cleaning Checklist',
            form_schema={'sections': []},
            is_active=1,
        )
        self.form_2 = DynamicForm.objects.create(
            company_id=1,
            form_name='Inspection Checklist',
            form_schema={'sections': []},
            is_active=1,
        )

        self.act_cleaning = ActivityMaster.objects.create(
            activity_title='Solar Panel Cleaning',
            activity_category='Cleaning',
            default_frequency='Weekly',
            estimated_duration='2 hrs',
            form=self.form_1,
            status='active',
            company_id=1,
        )
        self.act_inverter = ActivityMaster.objects.create(
            activity_title='Inverter Inspection',
            activity_category='Electrical',
            default_frequency='Monthly',
            estimated_duration='1 hr',
            status='active',
            company_id=1,
        )
        self.act_site = ActivityMaster.objects.create(
            activity_title='Site Inspection',
            activity_category='Inspection',
            default_frequency='Daily',
            estimated_duration='30 mins',
            form=self.form_2,
            status='active',
            company_id=1,
        )

    def test_wizard_step_sequence_and_choose_staff_column(self):
        res = self.client.get('/admin/projects/create')
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')

        # Verify step indicator labels in exact order 1..7
        step_markers = [
            ('data-step-indicator="1"', 'Client &amp; Site'),
            ('data-step-indicator="2"', 'Schedule &amp; Reporting'),
            ('data-step-indicator="3"', 'Team Assignment'),
            ('data-step-indicator="4"', 'Add Activity'),
            ('data-step-indicator="5"', 'Stock Allocation'),
            ('data-step-indicator="6"', 'Documents'),
            ('data-step-indicator="7"', 'Notes'),
        ]
        prev_idx = -1
        for indicator, label in step_markers:
            ind_pos = html.find(indicator)
            lbl_pos = html.find(label, ind_pos)
            self.assertGreater(ind_pos, prev_idx, f"Indicator {indicator} out of order")
            self.assertGreater(lbl_pos, ind_pos, f"Label {label} not inside {indicator}")
            prev_idx = lbl_pos

        # Verify form-step blocks: Step 3 = Team Assignment, Step 4 = Add Activity
        s3 = html.find('class="form-step" data-step="3"')
        s4 = html.find('class="form-step" data-step="4"')
        s5 = html.find('class="form-step" data-step="5"')
        self.assertTrue(0 < s3 < s4 < s5)

        step3_html = html[s3:s4]
        step4_html = html[s4:s5]

        self.assertIn('id="site_manager"', step3_html)
        self.assertIn('name="field_staff[]"', step3_html)
        self.assertNotIn('id="activitiesTable"', step3_html)

        self.assertIn('id="activitiesTable"', step4_html)
        self.assertNotIn('id="site_manager"', step4_html)

        # Verify Step 4 table columns in exact order
        expected_headers = [
            'Select',
            'Activity Details',
            'Category',
            'Frequency',
            'Attached Form',
            'Choose Staff',
            'Est. Duration',
        ]
        thead_start = step4_html.find('<thead')
        thead_end = step4_html.find('</thead>')
        thead_html = step4_html[thead_start:thead_end]
        header_pos = -1
        for header in expected_headers:
            idx = thead_html.find(header)
            self.assertGreater(idx, header_pos, f"Header '{header}' missing or out of order")
            header_pos = idx

        # Verify per-activity Choose Staff select element exists and starts without static options
        staff_sel_marker = f'name="activity_staff_{self.act_cleaning.id}"'
        self.assertIn(staff_sel_marker, step4_html)
        self.assertIn('Choose Staff', step4_html)

    def test_store_rejects_selected_activity_without_staff(self):
        initial_count = Project.objects.count()
        post_data = {
            'client_name': 'Missing Staff Client',
            'project_name': 'Missing Staff Project',
            'site_id': str(self.site.id),
            'start_date': '2026-01-01',
            'end_date': '2026-01-31',
            'reporting_frequency': 'Weekly',
            'site_manager': str(self.emp_manager.id),
            'field_staff[]': [str(self.emp_staff_1.id)],
            'selected_activities[]': [str(self.act_cleaning.id)],
            f'activity_frequency_{self.act_cleaning.id}': 'Weekly',
            f'activity_form_{self.act_cleaning.id}': str(self.form_1.id),
            f'activity_duration_{self.act_cleaning.id}': '2 hrs',
            # Intentionally omit activity_staff_<id>
        }
        res = self.client.post('/admin/projects/store', post_data, follow=True)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Project.objects.count(), initial_count)
        msgs = [str(m) for m in res.context['messages']]
        self.assertTrue(any('staff' in m.lower() for m in msgs), f"Expected validation message, got {msgs}")

    def test_store_rejects_staff_outside_selected_project_team(self):
        initial_count = Project.objects.count()
        post_data = {
            'client_name': 'Outside Staff Client',
            'project_name': 'Outside Staff Project',
            'site_id': str(self.site.id),
            'start_date': '2026-01-01',
            'end_date': '2026-01-31',
            'reporting_frequency': 'Weekly',
            'site_manager': str(self.emp_manager.id),
            'field_staff[]': [str(self.emp_staff_1.id)],
            'selected_activities[]': [str(self.act_cleaning.id)],
            f'activity_frequency_{self.act_cleaning.id}': 'Weekly',
            f'activity_form_{self.act_cleaning.id}': str(self.form_1.id),
            f'activity_staff_{self.act_cleaning.id}': str(self.emp_outside.id),
            f'activity_duration_{self.act_cleaning.id}': '2 hrs',
        }
        res = self.client.post('/admin/projects/store', post_data, follow=True)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Project.objects.count(), initial_count)
        msgs = [str(m) for m in res.context['messages']]
        self.assertTrue(any('project team' in m.lower() for m in msgs), f"Expected team validation error, got {msgs}")

    def test_activity_wise_assignment_persistence_generation_and_mobile_workflow(self):
        post_data = {
            'client_name': 'Activity Wise Solar Client',
            'project_name': 'Activity Wise 10MW Plant',
            'site_id': str(self.site.id),
            'start_date': '2026-01-01',
            'end_date': '2026-01-31',
            'reporting_frequency': 'Weekly',
            'site_manager': str(self.emp_manager.id),
            'field_staff[]': [str(self.emp_staff_1.id), str(self.emp_staff_2.id)],
            'selected_activities[]': [
                str(self.act_cleaning.id),
                str(self.act_inverter.id),
                str(self.act_site.id),
            ],
            # Cleaning -> Field Staff 1 (Rahul)
            f'activity_frequency_{self.act_cleaning.id}': 'Weekly',
            f'activity_form_{self.act_cleaning.id}': str(self.form_1.id),
            f'activity_staff_{self.act_cleaning.id}': str(self.emp_staff_1.id),
            f'activity_duration_{self.act_cleaning.id}': '2 hrs',
            # Inverter Inspection -> Site Manager (Amit)
            f'activity_frequency_{self.act_inverter.id}': 'Monthly',
            f'activity_form_{self.act_inverter.id}': '',
            f'activity_staff_{self.act_inverter.id}': str(self.emp_manager.id),
            f'activity_duration_{self.act_inverter.id}': '1.5 hrs',
            # Site Inspection -> Field Staff 2 (Poonam)
            f'activity_frequency_{self.act_site.id}': 'Daily',
            f'activity_form_{self.act_site.id}': str(self.form_2.id),
            f'activity_staff_{self.act_site.id}': str(self.emp_staff_2.id),
            f'activity_duration_{self.act_site.id}': '45 mins',
        }

        res = self.client.post('/admin/projects/store', post_data, follow=True)
        self.assertEqual(res.status_code, 200)

        project = Project.objects.get(client_name='Activity Wise Solar Client')
        self.assertEqual(project.site_manager, self.emp_manager.id)
        self.assertEqual(sorted(project.field_staff), sorted([self.emp_staff_1.id, self.emp_staff_2.id]))

        pa_clean = ProjectActivity.objects.get(project=project, activity=self.act_cleaning)
        pa_inv = ProjectActivity.objects.get(project=project, activity=self.act_inverter)
        pa_site = ProjectActivity.objects.get(project=project, activity=self.act_site)

        # Activity-wise employee assignments and settings preserved
        self.assertEqual(pa_clean.assigned_employee_id, self.emp_staff_1.id)
        self.assertEqual(pa_clean.frequency, 'Weekly')
        self.assertEqual(pa_clean.form_id, self.form_1.id)
        self.assertEqual(pa_clean.estimated_duration, '2 hrs')

        self.assertEqual(pa_inv.assigned_employee_id, self.emp_manager.id)
        self.assertEqual(pa_inv.frequency, 'Monthly')
        self.assertIsNone(pa_inv.form_id)
        self.assertEqual(pa_inv.estimated_duration, '1.5 hrs')

        self.assertEqual(pa_site.assigned_employee_id, self.emp_staff_2.id)
        self.assertEqual(pa_site.frequency, 'Daily')
        self.assertEqual(pa_site.form_id, self.form_2.id)
        self.assertEqual(pa_site.estimated_duration, '45 mins')

        # Generated instances use the exact activity-selected employee (not Site Manager generically)
        clean_insts = list(pa_clean.instances.all())
        inv_insts = list(pa_inv.instances.all())
        site_insts = list(pa_site.instances.all())

        self.assertGreater(len(clean_insts), 0)
        self.assertEqual(len(inv_insts), 1)
        self.assertEqual(len(site_insts), 31)

        self.assertTrue(all(i.assigned_employee_id == self.emp_staff_1.id for i in clean_insts))
        self.assertTrue(all(i.assigned_employee_id == self.emp_manager.id for i in inv_insts))
        self.assertTrue(all(i.assigned_employee_id == self.emp_staff_2.id for i in site_insts))

        # Test project_update date extension preserves existing assignments and assigns new occurrences to activity's employee
        # First simulate a manual reassignment on one instance to ensure it is NOT overwritten
        reassigned_inst = clean_insts[0]
        reassigned_inst.assigned_employee = self.emp_staff_2
        reassigned_inst.save(update_fields=['assigned_employee'])

        update_res = self.client.post(f'/admin/projects/{project.id}/update', {
            'client_name': project.client_name,
            'project_name': project.project_name,
            'site_id': str(self.site.id),
            'site_manager': str(self.emp_manager.id),
            'field_staff[]': [str(self.emp_staff_1.id), str(self.emp_staff_2.id)],
            'status': 'in_progress',
            'start_date': '2026-01-01',
            'end_date': '2026-02-28',
            'reporting_frequency': 'Weekly',
            'agreement': 'No',
        }, follow=True)
        self.assertEqual(update_res.status_code, 200)

        reassigned_inst.refresh_from_db()
        self.assertEqual(reassigned_inst.assigned_employee_id, self.emp_staff_2.id)

        feb_inv_inst = ProjectActivityInstance.objects.get(
            project_activity=pa_inv,
            scheduled_date=date(2026, 2, 1),
        )
        self.assertEqual(feb_inv_inst.assigned_employee_id, self.emp_manager.id)
        feb_clean_insts = pa_clean.instances.filter(scheduled_date__gte=date(2026, 2, 1))
        self.assertTrue(feb_clean_insts.exists())
        self.assertTrue(all(i.assigned_employee_id == self.emp_staff_1.id for i in feb_clean_insts))

        # Mobile API checks: each employee receives ONLY their assigned activities
        api_client = Client()

        res_rahul = api_client.get(f'/api/get-employee-activities?emp_id={self.emp_staff_1.id}&project_id={project.id}')
        self.assertEqual(res_rahul.status_code, 200)
        rahul_act_ids = {item['activity_id'] for item in res_rahul.json()['data']}
        self.assertEqual(rahul_act_ids, {self.act_cleaning.id})

        res_amit = api_client.get(f'/api/get-employee-activities?emp_id={self.emp_manager.id}&project_id={project.id}')
        self.assertEqual(res_amit.status_code, 200)
        amit_act_ids = {item['activity_id'] for item in res_amit.json()['data']}
        self.assertEqual(amit_act_ids, {self.act_inverter.id})

        res_poonam = api_client.get(f'/api/get-employee-activities?emp_id={self.emp_staff_2.id}&project_id={project.id}')
        self.assertEqual(res_poonam.status_code, 200)
        poonam_act_ids = {item['activity_id'] for item in res_poonam.json()['data']}
        # Poonam has Site Inspection + the manually reassigned Cleaning instance
        self.assertIn(self.act_site.id, poonam_act_ids)
        self.assertNotIn(self.act_inverter.id, poonam_act_ids)

        # Complete full mobile workflow on one of Rahul's Cleaning instances
        target_inst_id = res_rahul.json()['data'][0]['id']
        start_res = api_client.post('/api/start-activity-instance', {
            'emp_id': self.emp_staff_1.id,
            'instance_id': target_inst_id,
        })
        self.assertEqual(start_res.status_code, 200)

        photo_file = SimpleUploadedFile('before.jpg', b'jpegdata', content_type='image/jpeg')
        photo_res = api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_staff_1.id,
            'instance_id': target_inst_id,
            'photo_stage': 'Before',
            'photo': photo_file,
        })
        self.assertEqual(photo_res.status_code, 201)

        form_res = api_client.post(
            '/api/submit-activity-form',
            json.dumps({
                'emp_id': self.emp_staff_1.id,
                'instance_id': target_inst_id,
                'submission_data': {'Status': 'Clean'},
            }),
            content_type='application/json',
        )
        self.assertEqual(form_res.status_code, 200)

        comp_res = api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_staff_1.id,
            'instance_id': target_inst_id,
            'remarks': 'Done cleanly',
        })
        self.assertEqual(comp_res.status_code, 200)

        completed_inst = ProjectActivityInstance.objects.get(id=target_inst_id)
        self.assertEqual(completed_inst.status, 'Completed')
        self.assertEqual(completed_inst.assigned_employee_id, self.emp_staff_1.id)
        self.assertEqual(completed_inst.submitted_by_id, self.emp_staff_1.id)

    def test_legacy_project_activity_without_assigned_employee_preserves_existing_instances(self):
        legacy_proj = Project.objects.create(
            project_name='Legacy Project',
            client_name='Legacy Client',
            site_id=self.site.id,
            site_manager=self.emp_manager.id,
            field_staff=[self.emp_staff_1.id],
            start_date=date(2026, 1, 1),
            end_date=date(2026, 2, 28),
            company_id=1,
        )
        legacy_pa = ProjectActivity.objects.create(
            project=legacy_proj,
            activity=self.act_inverter,
            frequency='Monthly',
            start_date=date(2026, 1, 1),
            end_date=date(2026, 2, 28),
            assigned_employee=None,
            company_id=1,
        )
        existing_inst = ProjectActivityInstance.objects.create(
            project_activity=legacy_pa,
            project=legacy_proj,
            activity=self.act_inverter,
            scheduled_date=date(2026, 1, 1),
            due_date=date(2026, 1, 1),
            frequency='Monthly',
            assigned_employee=self.emp_staff_1,
            status='Pending',
            company_id=1,
        )

        ProjectActivityService.generate_instances_for_activity(legacy_pa)

        existing_inst.refresh_from_db()
        self.assertEqual(existing_inst.assigned_employee_id, self.emp_staff_1.id)
        feb_inst = ProjectActivityInstance.objects.get(
            project_activity=legacy_pa,
            scheduled_date=date(2026, 2, 1),
        )
        # Does NOT automatically assign to site_manager
        self.assertIsNone(feb_inst.assigned_employee_id)

    def test_project_creation_without_activities_remains_supported(self):
        res = self.client.post('/admin/projects/store', {
            'client_name': 'No Activity Client',
            'project_name': 'No Activity Project',
            'site_id': str(self.site.id),
            'start_date': '2026-01-01',
            'end_date': '2026-01-31',
            'reporting_frequency': 'Weekly',
            'site_manager': str(self.emp_manager.id),
        }, follow=True)
        self.assertEqual(res.status_code, 200)
        proj = Project.objects.get(client_name='No Activity Client')
        self.assertEqual(proj.project_activities.count(), 0)


class ProjectActivitiesFilterAndPaginationTests(TestCase):
    def setUp(self):
        AdminUser.objects.get_or_create(
            id=1,
            defaults={'name': 'Admin', 'email': 'admin@solarpro.local', 'password': 'pwd', 'company_id': 1, 'is_admin': 1, 'is_super_admin': False, 'status': 'active'},
        )
        self.client = Client()
        session = self.client.session
        session['user_id'] = 1
        session['is_admin'] = 1
        session['company_id'] = 1
        session['name'] = 'Admin'
        session.save()

        self.site = SiteMaster.objects.create(
            site_name='Ops Test Site',
            site_address='Plot 1',
            company_id=1,
        )
        self.emp = Employee.objects.create(
            name='Ops Tester',
            app_username='ops.tester',
            app_password='pwd',
            email='ops.tester@solarpro.local',
            company_id=1,
            status='active',
        )
        # Alphabetical order by (project_name, client_name): Alpha Plant comes first, Beta Plant second
        self.proj_alpha = Project.objects.create(
            project_name='Alpha Plant',
            client_name='Client Alpha',
            site_id=self.site.id,
            site_manager=self.emp.id,
            field_staff=[self.emp.id],
            start_date=date(2026, 1, 1),
            end_date=date(2035, 12, 31),
            company_id=1,
        )
        self.proj_beta = Project.objects.create(
            project_name='Beta Plant',
            client_name='Client Beta',
            site_id=self.site.id,
            site_manager=self.emp.id,
            field_staff=[self.emp.id],
            start_date=date(2026, 1, 1),
            end_date=date(2035, 12, 31),
            company_id=1,
        )

        self.act_daily = ActivityMaster.objects.create(
            activity_title='Daily Check',
            activity_category='Cleaning',
            default_frequency='Daily',
            status='active',
            company_id=1,
        )
        self.act_weekly = ActivityMaster.objects.create(
            activity_title='Weekly Check',
            activity_category='Inspection',
            default_frequency='Weekly',
            status='active',
            company_id=1,
        )
        self.act_monthly = ActivityMaster.objects.create(
            activity_title='Monthly Check',
            activity_category='Maintenance',
            default_frequency='Monthly',
            status='active',
            company_id=1,
        )
        self.act_quarterly = ActivityMaster.objects.create(
            activity_title='Quarterly Check',
            activity_category='Electrical',
            default_frequency='Quarterly',
            status='active',
            company_id=1,
        )
        self.act_half_yearly = ActivityMaster.objects.create(
            activity_title='Half-Yearly Check',
            activity_category='Safety',
            default_frequency='Half-Yearly',
            status='active',
            company_id=1,
        )
        self.act_yearly = ActivityMaster.objects.create(
            activity_title='Yearly Check',
            activity_category='Maintenance',
            default_frequency='Yearly',
            status='active',
            company_id=1,
        )

    def test_frequency_default_date_range_calculations(self):
        from apps.operations.views import get_frequency_default_date_range

        ref = date(2026, 11, 30)  # Monday, Nov 30, 2026

        # Daily: today through next 6 days (7 calendar days)
        self.assertEqual(
            get_frequency_default_date_range('Daily', ref),
            (date(2026, 11, 30), date(2026, 12, 6)),
        )
        # Weekly: current week (Mon Nov 30) + next 7 weeks (8 weeks total -> Sun Jan 24, 2027)
        self.assertEqual(
            get_frequency_default_date_range('Weekly', ref),
            (date(2026, 11, 30), date(2027, 1, 24)),
        )
        # Mid-week check (Wed Dec 2, 2026 -> Mon Nov 30 .. Sun Jan 24, 2027)
        self.assertEqual(
            get_frequency_default_date_range('Weekly', date(2026, 12, 2)),
            (date(2026, 11, 30), date(2027, 1, 24)),
        )
        # Monthly: current month (Nov 2026) + next 7 months (through Jun 30, 2027)
        self.assertEqual(
            get_frequency_default_date_range('Monthly', ref),
            (date(2026, 11, 1), date(2027, 6, 30)),
        )
        # Quarterly: current quarter (Q4 2026: Oct 1) + next 7 quarters (through Sep 30, 2028)
        self.assertEqual(
            get_frequency_default_date_range('Quarterly', ref),
            (date(2026, 10, 1), date(2028, 9, 30)),
        )
        # Half-Yearly: current half-year (H2 2026: Jul 1) + next 7 half-years (through Jun 30, 2030)
        self.assertEqual(
            get_frequency_default_date_range('Half-Yearly', ref),
            (date(2026, 7, 1), date(2030, 6, 30)),
        )
        # Yearly: current year (2026-01-01) + next 7 years (through 2033-12-31)
        self.assertEqual(
            get_frequency_default_date_range('Yearly', ref),
            (date(2026, 1, 1), date(2033, 12, 31)),
        )

    def test_default_project_daily_exclusion_of_yesterday_and_empty_projects(self):
        from datetime import timedelta
        from django.utils import timezone
        today = timezone.localdate()

        pa_alpha_daily = ProjectActivity.objects.create(
            project=self.proj_alpha, activity=self.act_daily, frequency='Daily', assigned_employee=self.emp, company_id=1
        )
        pa_alpha_weekly = ProjectActivity.objects.create(
            project=self.proj_alpha, activity=self.act_weekly, frequency='Weekly', assigned_employee=self.emp, company_id=1
        )
        pa_beta_daily = ProjectActivity.objects.create(
            project=self.proj_beta, activity=self.act_daily, frequency='Daily', assigned_employee=self.emp, company_id=1
        )

        inst_yesterday = ProjectActivityInstance.objects.create(
            project_activity=pa_alpha_daily, project=self.proj_alpha, activity=self.act_daily,
            scheduled_date=today - timedelta(days=1), frequency='Daily', assigned_employee=self.emp, company_id=1
        )
        inst_today = ProjectActivityInstance.objects.create(
            project_activity=pa_alpha_daily, project=self.proj_alpha, activity=self.act_daily,
            scheduled_date=today, frequency='Daily', assigned_employee=self.emp, company_id=1
        )
        inst_day6 = ProjectActivityInstance.objects.create(
            project_activity=pa_alpha_daily, project=self.proj_alpha, activity=self.act_daily,
            scheduled_date=today + timedelta(days=6), frequency='Daily', assigned_employee=self.emp, company_id=1
        )
        inst_day7 = ProjectActivityInstance.objects.create(
            project_activity=pa_alpha_daily, project=self.proj_alpha, activity=self.act_daily,
            scheduled_date=today + timedelta(days=7), frequency='Daily', assigned_employee=self.emp, company_id=1
        )
        inst_weekly_today = ProjectActivityInstance.objects.create(
            project_activity=pa_alpha_weekly, project=self.proj_alpha, activity=self.act_weekly,
            scheduled_date=today, frequency='Weekly', assigned_employee=self.emp, company_id=1
        )
        inst_beta_today = ProjectActivityInstance.objects.create(
            project_activity=pa_beta_daily, project=self.proj_beta, activity=self.act_daily,
            scheduled_date=today, frequency='Daily', assigned_employee=self.emp, company_id=1
        )

        # Opening page with no parameters selects first project (Alpha Plant), Daily frequency, and leaves date inputs empty
        res = self.client.get('/admin/project-activities')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['filters']['project'], str(self.proj_alpha.id))
        self.assertEqual(res.context['filters']['frequency'], 'Daily')
        self.assertEqual(res.context['filters']['from_date'], '')
        self.assertEqual(res.context['filters']['to_date'], '')

        ids = [i.id for i in res.context['instances']]
        self.assertEqual(ids, [inst_today.id, inst_day6.id])
        self.assertNotIn(inst_yesterday.id, ids)
        self.assertNotIn(inst_day7.id, ids)
        self.assertNotIn(inst_weekly_today.id, ids)
        self.assertNotIn(inst_beta_today.id, ids)

        # Verify no Schedule View regression markers and empty default From/To Date inputs
        html = res.content.decode('utf-8')
        self.assertIn('id="fromDateInput" class="form-control form-control-sm" value=""', html)
        self.assertIn('id="toDateInput" class="form-control form-control-sm" value=""', html)
        self.assertNotIn('Current Week', html)
        self.assertNotIn('Schedule View:', html)

        # Empty projects state handled gracefully without errors
        Project.objects.all().delete()
        empty_res = self.client.get('/admin/project-activities')
        self.assertEqual(empty_res.status_code, 200)
        self.assertFalse(empty_res.context['hasProjects'])
        self.assertIn('No projects available', empty_res.content.decode('utf-8'))

    def test_all_six_frequencies_filtering_and_boundaries(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.operations.views import get_frequency_default_date_range

        today = timezone.localdate()

        specs = [
            ('Daily', self.act_daily),
            ('Weekly', self.act_weekly),
            ('Monthly', self.act_monthly),
            ('Quarterly', self.act_quarterly),
            ('Half-Yearly', self.act_half_yearly),
            ('Yearly', self.act_yearly),
        ]

        created_by_freq = {}
        for freq_name, act_obj in specs:
            pa = ProjectActivity.objects.create(
                project=self.proj_alpha, activity=act_obj, frequency=freq_name, assigned_employee=self.emp, company_id=1
            )
            f_start, f_end = get_frequency_default_date_range(freq_name, today)
            in_start = ProjectActivityInstance.objects.create(
                project_activity=pa, project=self.proj_alpha, activity=act_obj,
                scheduled_date=f_start, frequency=freq_name, assigned_employee=self.emp, company_id=1
            )
            in_end = ProjectActivityInstance.objects.create(
                project_activity=pa, project=self.proj_alpha, activity=act_obj,
                scheduled_date=f_end, frequency=freq_name, assigned_employee=self.emp, company_id=1
            )
            before_out = ProjectActivityInstance.objects.create(
                project_activity=pa, project=self.proj_alpha, activity=act_obj,
                scheduled_date=f_start - timedelta(days=1), frequency=freq_name, assigned_employee=self.emp, company_id=1
            )
            after_out = ProjectActivityInstance.objects.create(
                project_activity=pa, project=self.proj_alpha, activity=act_obj,
                scheduled_date=f_end + timedelta(days=1), frequency=freq_name, assigned_employee=self.emp, company_id=1
            )
            created_by_freq[freq_name] = (in_start, in_end, before_out, after_out)

        for freq_name, _ in specs:
            res = self.client.get(f'/admin/project-activities?project={self.proj_alpha.id}&frequency={freq_name}')
            self.assertEqual(res.status_code, 200)
            in_start, in_end, before_out, after_out = created_by_freq[freq_name]
            ids = [i.id for i in res.context['instances']]
            self.assertEqual(ids, [in_start.id, in_end.id], f"Boundary mismatch for {freq_name}")
            self.assertNotIn(before_out.id, ids)
            self.assertNotIn(after_out.id, ids)

    def test_custom_date_range_validation_and_seven_per_page_pagination(self):
        from datetime import timedelta
        from django.utils import timezone

        today = timezone.localdate()
        pa = ProjectActivity.objects.create(
            project=self.proj_alpha, activity=self.act_daily, frequency='Daily', assigned_employee=self.emp, company_id=1
        )
        # Create 15 Daily instances inside [today, today + 6 days] across multiple activities or dates?
        # ProjectActivityInstance has unique_together ('project_activity', 'scheduled_date'), so create 3 Daily activities x 5 days = 15 occurrences
        daily_activities = [self.act_daily]
        for idx in range(2):
            daily_activities.append(ActivityMaster.objects.create(
                activity_title=f'Extra Daily Check {idx + 1}',
                activity_category='Cleaning',
                default_frequency='Daily',
                status='active',
                company_id=1,
            ))

        created_ids = []
        for act_obj in daily_activities:
            pa_item = ProjectActivity.objects.filter(project=self.proj_alpha, activity=act_obj).first() or ProjectActivity.objects.create(
                project=self.proj_alpha, activity=act_obj, frequency='Daily', assigned_employee=self.emp, company_id=1
            )
            for day_offset in range(5):
                inst = ProjectActivityInstance.objects.create(
                    project_activity=pa_item, project=self.proj_alpha, activity=act_obj,
                    scheduled_date=today + timedelta(days=day_offset), frequency='Daily', assigned_employee=self.emp, company_id=1
                )
                created_ids.append(inst.id)

        # Add an older custom-range instance
        old_inst = ProjectActivityInstance.objects.create(
            project_activity=pa, project=self.proj_alpha, activity=self.act_daily,
            scheduled_date=date(2026, 2, 10), frequency='Daily', assigned_employee=self.emp, company_id=1
        )

        # Page 1: 7 records
        p1 = self.client.get(f'/admin/project-activities?project={self.proj_alpha.id}&frequency=Daily')
        self.assertEqual(p1.status_code, 200)
        self.assertEqual(p1.context['page_obj'].paginator.count, 15)
        self.assertEqual(p1.context['page_obj'].paginator.num_pages, 3)
        self.assertEqual(len(p1.context['instances']), 7)
        self.assertFalse(p1.context['page_obj'].has_previous())
        self.assertTrue(p1.context['page_obj'].has_next())

        # Page 2: 7 records, filters retained in pagination links
        p2 = self.client.get(f'/admin/project-activities?page=2&project={self.proj_alpha.id}&frequency=Daily&from_date={today}&to_date={today + timedelta(days=6)}')
        self.assertEqual(p2.status_code, 200)
        self.assertEqual(len(p2.context['instances']), 7)
        self.assertTrue(p2.context['page_obj'].has_previous())
        self.assertTrue(p2.context['page_obj'].has_next())
        p2_html = p2.content.decode('utf-8')
        self.assertIn(
            f'project={self.proj_alpha.id}&frequency=Daily&from_date={today}&to_date={today + timedelta(days=6)}',
            p2_html,
        )
        self.assertIn('Page 2 of 3', p2_html)

        # Page 3: 1 record, Next disabled
        p3 = self.client.get(f'/admin/project-activities?page=3&project={self.proj_alpha.id}&frequency=Daily')
        self.assertEqual(p3.status_code, 200)
        self.assertEqual(len(p3.context['instances']), 1)
        self.assertTrue(p3.context['page_obj'].has_previous())
        self.assertFalse(p3.context['page_obj'].has_next())

        # No duplicates across pages
        all_paged_ids = [i.id for i in p1.context['instances']] + [i.id for i in p2.context['instances']] + [i.id for i in p3.context['instances']]
        self.assertEqual(len(all_paged_ids), 15)
        self.assertEqual(len(set(all_paged_ids)), 15)

        # Custom From/To Date overrides default range
        custom_res = self.client.get(
            f'/admin/project-activities?project={self.proj_alpha.id}&frequency=Daily&from_date=2026-02-01&to_date=2026-02-28'
        )
        self.assertEqual(custom_res.status_code, 200)
        self.assertEqual([i.id for i in custom_res.context['instances']], [old_inst.id])
        self.assertEqual(custom_res.context['filters']['from_date'], '2026-02-01')
        self.assertEqual(custom_res.context['filters']['to_date'], '2026-02-28')

        # Validation: From Date > To Date returns clear error and empty result
        bad_res = self.client.get(
            f'/admin/project-activities?project={self.proj_alpha.id}&frequency=Daily&from_date=2026-03-10&to_date=2026-03-01'
        )
        self.assertEqual(bad_res.status_code, 200)
        self.assertEqual(bad_res.context['dateError'], 'From Date cannot be later than To Date.')
        self.assertEqual(len(bad_res.context['instances']), 0)
        self.assertIn('From Date cannot be later than To Date.', bad_res.content.decode('utf-8'))

        # Existing View modal continues working
        view_res = self.client.get(f'/admin/project-activities/instance/{old_inst.id}')
        self.assertEqual(view_res.status_code, 200)
        self.assertIn('Daily Check', view_res.content.decode('utf-8'))

    def test_project_dropdown_enabled_and_preserves_manual_selection(self):
        import re
        from django.template.loader import render_to_string
        from django.utils import timezone

        today = timezone.localdate()
        pa_alpha = ProjectActivity.objects.create(
            project=self.proj_alpha, activity=self.act_daily, frequency='Daily', assigned_employee=self.emp, company_id=1
        )
        pa_beta = ProjectActivity.objects.create(
            project=self.proj_beta, activity=self.act_daily, frequency='Daily', assigned_employee=self.emp, company_id=1
        )
        inst_alpha = ProjectActivityInstance.objects.create(
            project_activity=pa_alpha, project=self.proj_alpha, activity=self.act_daily,
            scheduled_date=today, frequency='Daily', assigned_employee=self.emp, company_id=1
        )
        inst_beta = ProjectActivityInstance.objects.create(
            project_activity=pa_beta, project=self.proj_beta, activity=self.act_daily,
            scheduled_date=today, frequency='Daily', assigned_employee=self.emp, company_id=1
        )

        # Initial load selects first project, lists all projects, and does NOT disable #projectFilterSelect
        init_res = self.client.get('/admin/project-activities')
        self.assertEqual(init_res.status_code, 200)
        init_html = init_res.content.decode('utf-8')
        select_match = re.search(r'<select[^>]*id="projectFilterSelect"[^>]*>', init_html)
        self.assertIsNotNone(select_match)
        self.assertNotIn('disabled', select_match.group(0))
        self.assertIn(f'<option value="{self.proj_alpha.id}" selected>', init_html)
        self.assertIn(f'<option value="{self.proj_beta.id}" >', init_html)
        self.assertEqual([i.id for i in init_res.context['instances']], [inst_alpha.id])

        # Manual switch to second project updates records, retains selected project, preserves frequency & date range
        beta_res = self.client.get(
            f'/admin/project-activities?project={self.proj_beta.id}&frequency=Daily&from_date=2026-01-01&to_date=2027-12-31'
        )
        self.assertEqual(beta_res.status_code, 200)
        beta_html = beta_res.content.decode('utf-8')
        beta_select = re.search(r'<select[^>]*id="projectFilterSelect"[^>]*>', beta_html)
        self.assertIsNotNone(beta_select)
        self.assertNotIn('disabled', beta_select.group(0))
        self.assertEqual(beta_res.context['filters']['project'], str(self.proj_beta.id))
        self.assertEqual(beta_res.context['filters']['frequency'], 'Daily')
        self.assertEqual(beta_res.context['filters']['from_date'], '2026-01-01')
        self.assertEqual(beta_res.context['filters']['to_date'], '2027-12-31')
        self.assertIn(f'<option value="{self.proj_beta.id}" selected>', beta_html)
        self.assertEqual([i.id for i in beta_res.context['instances']], [inst_beta.id])

        # Even if template is rendered without legacy hasProjects context key, non-empty projects keep dropdown enabled
        req = self.client.get('/admin/project-activities').wsgi_request
        fallback_html = render_to_string(
            'admin/operation/project_activities.html',
            {
                'projects': [self.proj_alpha, self.proj_beta],
                'activities': [],
                'employees': [],
                'frequencyChoices': ['Daily', 'Weekly', 'Monthly', 'Quarterly', 'Half-Yearly', 'Yearly'],
                'frequencyDefaultRanges': {},
                'statusChoices': [],
                'metrics': {'total_instances': 0, 'pending': 0, 'completed': 0, 'exceptions': 0},
                'page_obj': init_res.context['page_obj'],
                'instances': [],
                'flag_details_map': {},
                'filters': {'project': '', 'frequency': 'Daily', 'from_date': '', 'to_date': '', 'activity': '', 'status': '', 'search': ''},
            },
            request=req,
        )
        fallback_select = re.search(r'<select[^>]*id="projectFilterSelect"[^>]*>', fallback_html)
        self.assertIsNotNone(fallback_select)
        self.assertNotIn('disabled', fallback_select.group(0))


class ActivityBeforeAfterPhotoWorkflowTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.mkdtemp(prefix='solarpro_photo_test_')
        self.media_override = override_settings(MEDIA_ROOT=self.media_dir)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(lambda: shutil.rmtree(self.media_dir, ignore_errors=True))

        self.api_client = Client()

        self.site = SiteMaster.objects.create(
            site_name='Photo Test Site',
            site_address='Plot 42',
            company_id=1,
        )
        self.emp_manager = Employee.objects.create(
            name='Site Manager User',
            app_username='sm.photo',
            app_password='pwd',
            email='sm.photo@solarpro.local',
            company_id=1,
            status='active',
        )
        self.emp_a = Employee.objects.create(
            name='Employee A',
            app_username='emp.a',
            app_password='pwd',
            email='emp.a@solarpro.local',
            company_id=1,
            status='active',
        )
        self.emp_b = Employee.objects.create(
            name='Employee B',
            app_username='emp.b',
            app_password='pwd',
            email='emp.b@solarpro.local',
            company_id=1,
            status='active',
        )
        self.emp_outsider = Employee.objects.create(
            name='Outsider Employee',
            app_username='emp.outsider',
            app_password='pwd',
            email='emp.outsider@solarpro.local',
            company_id=1,
            status='active',
        )

        self.project = Project.objects.create(
            project_name='Photo Workflow Plant',
            client_name='Solar Client',
            site_id=self.site.id,
            site_manager=self.emp_manager.id,
            field_staff=[self.emp_a.id, self.emp_b.id],
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
            company_id=1,
        )

        self.form = DynamicForm.objects.create(
            company_id=1,
            form_name='Module Cleaning Form',
            form_schema={
                'sections': [{'name': 'Checklist', 'rows': [{'id': 'q1', 'name': 'Clean', 'type': 'yes_no'}]}],
            },
            is_active=1,
        )

        self.activity = ActivityMaster.objects.create(
            activity_title='Panel Washing',
            activity_category='Cleaning',
            default_frequency='Daily',
            form=self.form,
            photo_required=True,
            status='active',
            company_id=1,
        )

        self.form_config = ActivityFormConfiguration.objects.create(
            activity=self.activity,
            form_title='Panel Washing Form Config',
            is_active=True,
            company_id=1,
        )
        self.photo_setting = ActivityFormPhotoSetting.objects.create(
            form_config=self.form_config,
            enable_photo_capture=True,
            before_photo_required=True,
            after_photo_required=True,
            optional_photo=False,
        )

        self.project_activity = ProjectActivity.objects.create(
            project=self.project,
            activity=self.activity,
            form=self.form,
            assigned_employee=self.emp_a,
            frequency='Daily',
            company_id=1,
        )

        self.inst_a = ProjectActivityInstance.objects.create(
            project_activity=self.project_activity,
            project=self.project,
            activity=self.activity,
            scheduled_date=date(2026, 11, 30),
            frequency='Daily',
            assigned_employee=self.emp_a,
            status='Pending',
            company_id=1,
        )
        self.inst_b = ProjectActivityInstance.objects.create(
            project_activity=self.project_activity,
            project=self.project,
            activity=self.activity,
            scheduled_date=date(2026, 12, 1),
            frequency='Daily',
            assigned_employee=self.emp_b,
            status='Pending',
            company_id=1,
        )
        self.inst_unassigned = ProjectActivityInstance.objects.create(
            project_activity=self.project_activity,
            project=self.project,
            activity=self.activity,
            scheduled_date=date(2026, 12, 2),
            frequency='Daily',
            assigned_employee=None,
            status='Pending',
            company_id=1,
        )

    def _dummy_photo(self, name='test.jpg', content=b'fake-jpeg-bytes'):
        return SimpleUploadedFile(name, content, content_type='image/jpeg')

    # --- Authorization Tests ---

    def test_assigned_employee_can_upload_before_and_after_photos(self):
        res_before = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'Before',
            'latitude': '18.5204',
            'longitude': '73.8567',
            'photo': self._dummy_photo('before.jpg'),
        })
        self.assertEqual(res_before.status_code, 201)
        data_before = res_before.json()
        self.assertTrue(data_before['status'])
        self.assertTrue(data_before['success'])
        self.assertEqual(data_before['instance_id'], self.inst_a.id)
        self.assertEqual(data_before['activity_status'], 'In Progress')
        self.assertEqual(data_before['photo']['photo_stage'], 'Before')
        self.assertEqual(data_before['photo']['stage'], 'Before')

        res_after = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'After',
            'photo': self._dummy_photo('after.jpg'),
        })
        self.assertEqual(res_after.status_code, 201)
        data_after = res_after.json()
        self.assertEqual(data_after['instance_id'], self.inst_a.id)
        self.assertEqual(data_after['activity_status'], 'In Progress')
        self.assertEqual(self.inst_a.photos.count(), 2)
        self.assertTrue(all(p.instance_id == self.inst_a.id for p in self.inst_a.photos.all()))

    def test_employee_cannot_modify_another_employees_activity(self):
        # Employee A cannot upload photo to Employee B's activity
        res_photo = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_b.id,
            'photo_stage': 'Before',
            'photo': self._dummy_photo('unauth.jpg'),
        })
        self.assertEqual(res_photo.status_code, 403)
        self.assertFalse(res_photo.json()['status'])
        self.assertEqual(
            res_photo.json()['error'],
            'You are not authorized to perform actions on this activity.',
        )
        self.assertEqual(self.inst_b.photos.count(), 0)
        self.inst_b.refresh_from_db()
        self.assertEqual(self.inst_b.status, 'Pending')

        # Employee A cannot start Employee B's activity
        res_start = self.api_client.post('/api/start-activity-instance', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_b.id,
        })
        self.assertEqual(res_start.status_code, 403)
        self.inst_b.refresh_from_db()
        self.assertEqual(self.inst_b.status, 'Pending')
        self.assertIsNone(self.inst_b.actual_start_time)

        # Employee A cannot submit form on Employee B's activity
        res_form = self.api_client.post(
            '/api/submit-activity-form',
            json.dumps({
                'emp_id': self.emp_a.id,
                'instance_id': self.inst_b.id,
                'submission_data': {'q1': 'Yes'},
            }),
            content_type='application/json',
        )
        self.assertEqual(res_form.status_code, 403)
        self.inst_b.refresh_from_db()
        self.assertIsNone(self.inst_b.form_submission_id)

        # Employee A cannot complete Employee B's activity
        res_complete = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_b.id,
            'remarks': 'Hijack attempt',
        })
        self.assertEqual(res_complete.status_code, 403)
        self.inst_b.refresh_from_db()
        self.assertEqual(self.inst_b.status, 'Pending')
        self.assertIsNone(self.inst_b.submitted_by_id)

    def test_site_manager_can_act_on_unassigned_activity_but_not_assigned_to_other(self):
        # Site manager cannot act on activity explicitly assigned to Employee B
        res_assigned = self.api_client.post('/api/start-activity-instance', {
            'emp_id': self.emp_manager.id,
            'instance_id': self.inst_b.id,
        })
        self.assertEqual(res_assigned.status_code, 403)

        # Site manager CAN act on unassigned activity in their project
        res_unassigned = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_manager.id,
            'instance_id': self.inst_unassigned.id,
            'photo_stage': 'Before',
            'photo': self._dummy_photo('sm_before.jpg'),
        })
        self.assertEqual(res_unassigned.status_code, 201)
        self.inst_unassigned.refresh_from_db()
        self.assertEqual(self.inst_unassigned.status, 'In Progress')

    def test_non_project_employee_denied_with_403(self):
        for target_inst in (self.inst_a, self.inst_unassigned):
            res_start = self.api_client.post('/api/start-activity-instance', {
                'emp_id': self.emp_outsider.id,
                'instance_id': target_inst.id,
            })
            self.assertEqual(res_start.status_code, 403)

            res_photo = self.api_client.post('/api/upload-activity-photo', {
                'emp_id': self.emp_outsider.id,
                'instance_id': target_inst.id,
                'photo_stage': 'Before',
                'photo': self._dummy_photo('outsider.jpg'),
            })
            self.assertEqual(res_photo.status_code, 403)

            res_form = self.api_client.post(
                '/api/submit-activity-form',
                json.dumps({
                    'emp_id': self.emp_outsider.id,
                    'instance_id': target_inst.id,
                    'submission_data': {'q1': 'No'},
                }),
                content_type='application/json',
            )
            self.assertEqual(res_form.status_code, 403)

            res_comp = self.api_client.post('/api/complete-activity-instance', {
                'emp_id': self.emp_outsider.id,
                'instance_id': target_inst.id,
            })
            self.assertEqual(res_comp.status_code, 403)

    def test_session_authenticated_employee_cannot_spoof_employee_id(self):
        session_client = Client()
        session = session_client.session
        session['user_id'] = self.emp_b.id
        session['is_admin'] = 0
        session.save()

        # Employee B session sends Employee A's emp_id trying to modify inst_a
        res = session_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'Before',
            'photo': self._dummy_photo('spoof.jpg'),
        })
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.inst_a.photos.count(), 0)

        # Employee B session matching its own emp_id succeeds on inst_b
        res_ok = session_client.post('/api/upload-activity-photo', {
            'employee_id': self.emp_b.id,
            'instance_id': self.inst_b.id,
            'photo_stage': 'Before',
            'photo': self._dummy_photo('legit.jpg'),
        })
        self.assertEqual(res_ok.status_code, 201)

    # --- Photo Stage Validation, Sequence & Status Transitions ---

    def test_invalid_or_missing_photo_stage_returns_422_without_fallback(self):
        for bad_stage in ('', 'During', 'Unknown'):
            payload = {
                'emp_id': self.emp_a.id,
                'instance_id': self.inst_a.id,
                'photo': self._dummy_photo('bad.jpg'),
            }
            if bad_stage != '':
                payload['photo_stage'] = bad_stage
            res = self.api_client.post('/api/upload-activity-photo', payload)
            self.assertEqual(res.status_code, 422, f"Expected 422 for stage='{bad_stage}'")
            self.assertFalse(res.json()['status'])

        self.assertEqual(self.inst_a.photos.count(), 0)
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.status, 'Pending')

    def test_stage_normalization_accepts_case_variants(self):
        res_b = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': ' before ',
            'photo': self._dummy_photo('b.jpg'),
        })
        self.assertEqual(res_b.status_code, 201)
        self.assertEqual(res_b.json()['photo']['photo_stage'], 'Before')

        res_i = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'INTERMEDIATE',
            'photo': self._dummy_photo('i.jpg'),
        })
        self.assertEqual(res_i.status_code, 201)
        self.assertEqual(res_i.json()['photo']['photo_stage'], 'Intermediate')

    def test_after_and_intermediate_rejected_before_before_photo(self):
        # After without Before -> 422
        res_after = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'After',
            'photo': self._dummy_photo('after_early.jpg'),
        })
        self.assertEqual(res_after.status_code, 422)
        self.assertEqual(
            res_after.json()['error'],
            'Before photo must be uploaded before uploading After photo.',
        )

        # Intermediate without Before -> 422
        res_inter = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'Intermediate',
            'photo': self._dummy_photo('inter_early.jpg'),
        })
        self.assertEqual(res_inter.status_code, 422)
        self.assertEqual(self.inst_a.photos.count(), 0)
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.status, 'Pending')

    def test_status_transitions_timestamps_and_intermediate_preservation(self):
        # 1. Before photo changes Pending -> In Progress and sets actual_start_time
        self.assertEqual(self.inst_a.status, 'Pending')
        self.assertIsNone(self.inst_a.actual_start_time)

        res_before = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'Before',
            'photo': self._dummy_photo('before.jpg'),
        })
        self.assertEqual(res_before.status_code, 201)
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.status, 'In Progress')
        self.assertIsNotNone(self.inst_a.actual_start_time)
        start_time_before = self.inst_a.actual_start_time

        # 2. Intermediate photo preserves In Progress and original actual_start_time
        res_inter = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'Intermediate',
            'photo': self._dummy_photo('inter.jpg'),
        })
        self.assertEqual(res_inter.status_code, 201)
        self.assertEqual(res_inter.json()['instance_id'], self.inst_a.id)
        self.assertEqual(res_inter.json()['activity_status'], 'In Progress')
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.status, 'In Progress')
        self.assertEqual(self.inst_a.actual_start_time, start_time_before)

        # 3. After photo preserves In Progress and original actual_start_time
        res_after = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'After',
            'photo': self._dummy_photo('after.jpg'),
        })
        self.assertEqual(res_after.status_code, 201)
        self.assertEqual(res_after.json()['instance_id'], self.inst_a.id)
        self.assertEqual(res_after.json()['activity_status'], 'In Progress')
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.status, 'In Progress')
        self.assertEqual(self.inst_a.actual_start_time, start_time_before)

        # 4. If somehow Pending already has a Before photo, Intermediate does NOT move Pending -> In Progress
        ProjectActivityPhoto.objects.create(
            instance=self.inst_b,
            photo_stage='Before',
            photo_file='activity_photos/seeded_before.jpg',
            uploaded_by=self.emp_b,
        )
        res_b_inter = self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_b.id,
            'instance_id': self.inst_b.id,
            'photo_stage': 'Intermediate',
            'photo': self._dummy_photo('b_inter.jpg'),
        })
        self.assertEqual(res_b_inter.status_code, 201)
        self.assertEqual(res_b_inter.json()['activity_status'], 'Pending')
        self.inst_b.refresh_from_db()
        self.assertEqual(self.inst_b.status, 'Pending')

    def test_terminal_states_reject_photo_uploads(self):
        for terminal_status in ('Completed', 'Unable to Complete', 'Exception Reported', 'Under Review', 'Rejected'):
            self.inst_a.status = terminal_status
            self.inst_a.save(update_fields=['status'])
            res = self.api_client.post('/api/upload-activity-photo', {
                'emp_id': self.emp_a.id,
                'instance_id': self.inst_a.id,
                'photo_stage': 'Before',
                'photo': self._dummy_photo('terminal.jpg'),
            })
            self.assertEqual(res.status_code, 400, f"Expected 400 for status='{terminal_status}'")
            self.assertEqual(self.inst_a.photos.count(), 0)

    def test_failed_db_photo_create_cleans_up_orphaned_file(self):
        upload_subdir = os.path.join(self.media_dir, 'activity_photos')
        with patch('apps.api.views.ProjectActivityPhoto.objects.create', side_effect=RuntimeError('DB failure')):
            res = self.api_client.post('/api/upload-activity-photo', {
                'emp_id': self.emp_a.id,
                'instance_id': self.inst_a.id,
                'photo_stage': 'Before',
                'photo': self._dummy_photo('orphan_check.jpg'),
            })
        self.assertEqual(res.status_code, 500)
        files_left = os.listdir(upload_subdir) if os.path.exists(upload_subdir) else []
        self.assertEqual(files_left, [])
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.status, 'Pending')

    # --- Completion & Precedence Tests ---

    def test_completion_requires_both_before_and_after_photos_and_succeeds(self):
        # 1. Missing Before -> 422
        res_no_photos = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
        })
        self.assertEqual(res_no_photos.status_code, 422)
        self.assertIn('Before Photo', res_no_photos.json()['error'])
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.status, 'Pending')
        self.assertIsNone(self.inst_a.actual_completion_time)

        # 2. Upload Before only -> status In Progress; completion still fails 422 for missing After
        self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'Before',
            'photo': self._dummy_photo('before.jpg'),
        })
        res_no_after = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
        })
        self.assertEqual(res_no_after.status_code, 422)
        self.assertIn('After Photo', res_no_after.json()['error'])
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.status, 'In Progress')
        self.assertIsNone(self.inst_a.actual_completion_time)

        # 3. Upload After -> completion succeeds -> status Completed
        self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'After',
            'photo': self._dummy_photo('after.jpg'),
        })
        res_done = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'remarks': 'Cleaned all arrays',
        })
        self.assertEqual(res_done.status_code, 200)
        self.assertEqual(res_done.json()['status'], 'Completed')
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.status, 'Completed')
        self.assertEqual(self.inst_a.submitted_by_id, self.emp_a.id)
        self.assertIsNotNone(self.inst_a.submitted_at)
        self.assertIsNotNone(self.inst_a.actual_completion_time)
        self.assertEqual(self.inst_a.completion_remarks, 'Cleaned all arrays')

    def test_already_completed_and_terminal_states_cannot_be_completed(self):
        # Complete legitimately first
        ProjectActivityPhoto.objects.create(instance=self.inst_a, photo_stage='Before', photo_file='a.jpg')
        ProjectActivityPhoto.objects.create(instance=self.inst_a, photo_stage='After', photo_file='b.jpg')
        self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'remarks': 'First completion',
        })
        self.inst_a.refresh_from_db()
        orig_completed_at = self.inst_a.actual_completion_time

        # Repeat complete -> 400 and timestamps/remarks preserved
        res_repeat = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'remarks': 'Overwrite attempt',
        })
        self.assertEqual(res_repeat.status_code, 400)
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.actual_completion_time, orig_completed_at)
        self.assertEqual(self.inst_a.completion_remarks, 'First completion')

        # Other terminal/exception states -> 400
        for bad_state in ('Unable to Complete', 'Exception Reported', 'Under Review', 'Rejected'):
            self.inst_b.status = bad_state
            self.inst_b.save(update_fields=['status'])
            res_bad = self.api_client.post('/api/complete-activity-instance', {
                'emp_id': self.emp_b.id,
                'instance_id': self.inst_b.id,
            })
            self.assertEqual(res_bad.status_code, 400, f"Expected 400 for status='{bad_state}'")
            self.inst_b.refresh_from_db()
            self.assertEqual(self.inst_b.status, bad_state)

    def test_enable_photo_capture_false_ignores_stale_required_flags(self):
        # Even with before_photo_required=True and after_photo_required=True and ActivityMaster.photo_required=True,
        # enable_photo_capture=False means photo capture is disabled.
        self.photo_setting.enable_photo_capture = False
        self.photo_setting.before_photo_required = True
        self.photo_setting.after_photo_required = True
        self.photo_setting.save()

        res = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'remarks': 'No photos needed when capture disabled',
        })
        self.assertEqual(res.status_code, 200)
        self.inst_a.refresh_from_db()
        self.assertEqual(self.inst_a.status, 'Completed')

    def test_dynamic_form_schema_photo_settings_precedence_and_legacy_fallback(self):
        # Disable ActivityFormConfiguration so Priority 2 (form_schema) takes effect
        self.form_config.is_active = False
        self.form_config.save()

        self.form.form_schema = {
            'photo_settings': {
                'enable_photo_capture': True,
                'before_photo_required': True,
                'after_photo_required': False,
            },
            'sections': [],
        }
        self.form.save()

        # Missing Before -> 422
        res_fail = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
        })
        self.assertEqual(res_fail.status_code, 422)

        # Upload Before only -> succeeds because after_photo_required is False in form_schema
        self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
            'photo_stage': 'Before',
            'photo': self._dummy_photo('b_schema.jpg'),
        })
        res_ok = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_a.id,
            'instance_id': self.inst_a.id,
        })
        self.assertEqual(res_ok.status_code, 200)

        # Priority 3: Legacy ActivityMaster.photo_required fallback when no config & no schema photo_settings
        self.form.form_schema = {'sections': []}
        self.form.save()
        self.activity.photo_required = True
        self.activity.save()

        res_legacy_fail = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_b.id,
            'instance_id': self.inst_b.id,
        })
        self.assertEqual(res_legacy_fail.status_code, 422)

        self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_b.id,
            'instance_id': self.inst_b.id,
            'photo_stage': 'Before',
            'photo': self._dummy_photo('legacy_b.jpg'),
        })
        # Still needs After under legacy photo_required=True
        res_legacy_need_after = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_b.id,
            'instance_id': self.inst_b.id,
        })
        self.assertEqual(res_legacy_need_after.status_code, 422)

        self.api_client.post('/api/upload-activity-photo', {
            'emp_id': self.emp_b.id,
            'instance_id': self.inst_b.id,
            'photo_stage': 'After',
            'photo': self._dummy_photo('legacy_a.jpg'),
        })
        res_legacy_ok = self.api_client.post('/api/complete-activity-instance', {
            'emp_id': self.emp_b.id,
            'instance_id': self.inst_b.id,
        })
        self.assertEqual(res_legacy_ok.status_code, 200)
        self.inst_b.refresh_from_db()
        self.assertEqual(self.inst_b.status, 'Completed')


