import json
from datetime import date
from django.test import TestCase, Client
from apps.authentication.models import AdminUser
from apps.dynamic_forms.flag_service import (
    evaluate_form_submission,
    format_submission_answers,
    get_instance_flag_details,
)
from apps.dynamic_forms.models import DynamicForm, FormSubmission
from apps.employees.models import Employee
from apps.masters.models import ActivityMaster, SiteMaster
from apps.operations.models import (
    Project,
    ProjectActivity,
    ProjectActivityInstance,
    ProjectActivityPhoto,
)


class DynamicFormFlagManagementTests(TestCase):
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
            site_name='Alpha Site',
            site_address='Plot 12',
            company_id=1,
        )
        self.employee = Employee.objects.create(
            name='Test Technician',
            app_username='tech.flagtest',
            app_password='pwd',
            email='tech.flagtest@solarpro.local',
            company_id=1,
            status='active',
        )
        self.project = Project.objects.create(
            project_name='Plant Alpha',
            client_name='Client Alpha',
            site_id=self.site.id,
            site_manager=self.employee.id,
            field_staff=[self.employee.id],
            start_date=date(2026, 5, 1),
            end_date=date(2026, 5, 31),
            company_id=1,
        )
        self.activity = ActivityMaster.objects.create(
            activity_title='Array Inspection',
            activity_category='Inspection',
            default_frequency='Weekly',
            status='active',
            company_id=1,
        )

    def test_builder_ui_removes_manual_add_flag_and_includes_automatic_flag_controls(self):
        res = self.client.get('/admin/forms/create')
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')

        # Manual Section 4 Add Flags removed
        self.assertNotIn('4. Add Flags', html)
        self.assertNotIn('id="addFlagBtn"', html)
        self.assertNotIn('id="flagsWrapper"', html)
        self.assertNotIn('id="noFlagsNotice"', html)

        # Inline Flag column & preview Flag column present
        self.assertIn('checkpoint-flag-wrapper', html)
        self.assertIn('checkpoint-flag-condition', html)
        self.assertIn('Greater than or equal to (&gt;=)', html)
        self.assertIn('Less than or equal to (&lt;=)', html)
        self.assertIn('<option value="none">None</option>', html)
        self.assertIn('isFlagColumnName', html)
        self.assertIn('<th width="110px">Flag</th>', html)
        self.assertIn('resolveDefaultFlagValue', html)
        self.assertIn('applyDefaultNok', html)
        self.assertIn('CHECK_TYPE_LABELS', html)

        # Preview rendering JS must not embed condition dropdown controls inside previewTable
        preview_fn_start = html.find('function renderPreview()')
        preview_fn_end = html.find('function snapshotCurrentRows()', preview_fn_start)
        if preview_fn_end == -1:
            preview_fn_end = html.find("$(document).on('keyup input change'", preview_fn_start)
        preview_fn = html[preview_fn_start:preview_fn_end]
        self.assertNotIn('<select', preview_fn)
        self.assertNotIn('Greater than or equal to', preview_fn)
        self.assertNotIn('Less than or equal to', preview_fn)

    def test_form_persistence_and_edit_retention_including_none_condition(self):
        schema_payload = {
            'columns': ['Block A', 'Block B'],
            'sections': [
                {
                    'name': 'Section One',
                    'rows': [
                        {
                            'id': 'cp_vis_1',
                            'name': 'Surface Check',
                            'type': 'visual',
                            'unit': 'Nos',
                            'flag_value': 'NOK',
                            'flag_condition': 'exact',
                        },
                        {
                            'id': 'cp_num_gte',
                            'name': 'Thermal Reading',
                            'type': 'number',
                            'unit': 'deg C',
                            'flag_value': '14',
                            'flag_condition': '>=',
                        },
                        {
                            'id': 'cp_num_none',
                            'name': 'Aux Reading',
                            'type': 'number',
                            'unit': 'V',
                            'flag_value': '25',
                            'flag_condition': 'none',
                        },
                    ],
                }
            ],
            'flags': [
                {
                    'checkpoint_id': 'cp_vis_1',
                    'section': 'Section One',
                    'question': 'Surface Check',
                    'question_type': 'visual',
                    'unit': 'Nos',
                    'operator': 'equals',
                    'value': 'NOK',
                },
                {
                    'checkpoint_id': 'cp_num_gte',
                    'section': 'Section One',
                    'question': 'Thermal Reading',
                    'question_type': 'number',
                    'unit': 'deg C',
                    'operator': '>=',
                    'value': '14',
                },
            ],
        }

        store_res = self.client.post('/admin/forms/store', {
            'form_name': 'Checklist Persistence Test',
            'description': 'Initial description',
            'form_schema': json.dumps(schema_payload),
            'project_ids[]': [str(self.project.id)],
        }, follow=False)
        self.assertEqual(store_res.status_code, 302)

        form = DynamicForm.objects.get(form_name='Checklist Persistence Test')
        self.assertEqual(form.form_schema['sections'][0]['rows'][2]['flag_condition'], 'none')
        self.assertEqual(form.form_schema['sections'][0]['rows'][2]['flag_value'], '25')

        # Edit page loads saved schema with all flag configurations intact
        edit_res = self.client.get(f'/admin/forms/{form.id}/edit')
        self.assertEqual(edit_res.status_code, 200)
        edit_html = edit_res.content.decode('utf-8')
        self.assertIn('cp_vis_1', edit_html)
        self.assertIn('cp_num_gte', edit_html)
        self.assertIn('cp_num_none', edit_html)

        # Unrelated form metadata edit preserves flag configurations
        schema_payload['columns'].append('Remark')
        upd_res = self.client.post(f'/admin/forms/{form.id}/update', {
            'form_name': 'Checklist Persistence Test Renamed',
            'description': 'Updated description',
            'form_schema': json.dumps(schema_payload),
            'project_ids[]': [str(self.project.id)],
        }, follow=False)
        self.assertEqual(upd_res.status_code, 302)
        form.refresh_from_db()
        self.assertEqual(form.form_schema['sections'][0]['rows'][0]['flag_value'], 'NOK')
        self.assertEqual(form.form_schema['sections'][0]['rows'][1]['flag_condition'], '>=')
        self.assertEqual(form.form_schema['sections'][0]['rows'][2]['flag_condition'], 'none')

    def test_exact_matching_for_text_and_choice_without_numeric_coercion(self):
        schema = {
            'columns': ['Unit 1'],
            'sections': [
                {
                    'name': 'General',
                    'rows': [
                        {'id': 'c1', 'name': 'Cleanliness', 'type': 'ok_nok', 'unit': 'OK/NOK', 'flag_value': 'NOK', 'flag_condition': 'exact'},
                        {'id': 'c2', 'name': 'Visual Status', 'type': 'visual', 'unit': 'OK/NOK', 'flag_value': 'OK', 'flag_condition': 'exact'},
                        {'id': 'c3', 'name': 'Code Label', 'type': 'text', 'unit': '', 'flag_value': '14', 'flag_condition': 'exact'},
                    ],
                }
            ],
        }

        # Exact match NOK triggers, OK does not trigger on NOK rule, and "No" synonym does not trigger NOK rule
        flagged, details = evaluate_form_submission(schema, {
            'sections': [{
                'name': 'General',
                'rows': [
                    {'id': 'c1', 'name': 'Cleanliness', 'answers': {'Unit 1': 'NOK'}},
                    {'id': 'c2', 'name': 'Visual Status', 'answers': {'Unit 1': 'NOK'}},
                    {'id': 'c3', 'name': 'Code Label', 'answers': {'Unit 1': '14.0'}},
                ],
            }]
        })
        self.assertTrue(flagged)
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]['checkpoint'], 'Cleanliness')
        self.assertEqual(details[0]['condition'], 'Exact Match')
        self.assertEqual(details[0]['employee_value'], 'NOK')

        # "No" must not match "NOK" under exact matching; "14.0" must not match text "14"
        flagged_no, details_no = evaluate_form_submission(schema, {
            'sections': [{
                'name': 'General',
                'rows': [
                    {'id': 'c1', 'name': 'Cleanliness', 'answers': {'Unit 1': 'No'}},
                    {'id': 'c2', 'name': 'Visual Status', 'answers': {'Unit 1': 'OK'}},
                    {'id': 'c3', 'name': 'Code Label', 'answers': {'Unit 1': '14'}},
                ],
            }]
        })
        self.assertTrue(flagged_no)
        self.assertEqual({d['checkpoint'] for d in details_no}, {'Visual Status', 'Code Label'})

    def test_numeric_conditions_gte_lte_none_and_empty_answers(self):
        schema_gte = {
            'columns': ['Col 1'],
            'sections': [{
                'name': 'Electrical',
                'rows': [{'id': 'n1', 'name': 'Temp', 'type': 'number', 'unit': 'deg C', 'flag_value': '14', 'flag_condition': '>='}],
            }],
        }
        for val, expected in [('10', False), ('13', False), ('14', True), ('15', True), ('20', True), ('9', False), ('', False), (None, False)]:
            flagged, details = evaluate_form_submission(schema_gte, {
                'sections': [{'name': 'Electrical', 'rows': [{'id': 'n1', 'name': 'Temp', 'answers': {'Col 1': val}}]}]
            })
            self.assertEqual(flagged, expected, f"Failed >= 14 for value={val!r}")
            if expected:
                self.assertEqual(details[0]['condition'], '>= 14')

        schema_lte = {
            'columns': ['Col 1'],
            'sections': [{
                'name': 'Electrical',
                'rows': [{'id': 'n2', 'name': 'Temp', 'type': 'number', 'unit': 'deg C', 'flag_value': '14', 'flag_condition': '<='}],
            }],
        }
        for val, expected in [('10', True), ('13', True), ('14', True), ('15', False), ('20', False), ('', False), (None, False)]:
            flagged, details = evaluate_form_submission(schema_lte, {
                'sections': [{'name': 'Electrical', 'rows': [{'id': 'n2', 'name': 'Temp', 'answers': {'Col 1': val}}]}]
            })
            self.assertEqual(flagged, expected, f"Failed <= 14 for value={val!r}")
            if expected:
                self.assertEqual(details[0]['condition'], '<= 14')

        schema_none = {
            'columns': ['Col 1'],
            'sections': [{
                'name': 'Electrical',
                'rows': [{'id': 'n3', 'name': 'Temp', 'type': 'number', 'unit': 'deg C', 'flag_value': '14', 'flag_condition': 'none'}],
                'flags': [{'checkpoint_id': 'n3', 'question': 'Temp', 'question_type': 'number', 'operator': '>=', 'value': '14'}],
            }],
        }
        for val in ['10', '14', '20']:
            flagged, details = evaluate_form_submission(schema_none, {
                'sections': [{'name': 'Electrical', 'rows': [{'id': 'n3', 'name': 'Temp', 'answers': {'Col 1': val}}]}]
            })
            self.assertFalse(flagged)
            self.assertEqual(details, [])

    def test_deduplication_and_section_isolation(self):
        schema = {
            'columns': ['Col 1', 'Col 2'],
            'sections': [
                {
                    'name': 'Block One',
                    'rows': [{'id': 'r1', 'name': 'Inspection', 'type': 'ok_nok', 'unit': 'OK/NOK', 'flag_value': 'NOK', 'flag_condition': 'exact'}],
                },
                {
                    'name': 'Block Two',
                    'rows': [{'id': 'r2', 'name': 'Inspection', 'type': 'ok_nok', 'unit': 'OK/NOK', 'flag_value': 'OK', 'flag_condition': 'exact'}],
                },
            ],
        }
        # Both columns trigger on Block One (must count once, no duplicate), and Block Two has NOK (not OK) -> no flag
        flagged, details = evaluate_form_submission(schema, {
            'sections': [
                {'name': 'Block One', 'rows': [{'name': 'Inspection', 'answers': {'Col 1': 'NOK', 'Col 2': 'NOK'}}]},
                {'name': 'Block Two', 'rows': [{'name': 'Inspection', 'answers': {'Col 1': 'NOK', 'Col 2': 'NOK'}}]},
            ]
        })
        self.assertTrue(flagged)
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]['section'], 'Block One')
        self.assertEqual(details[0]['employee_value'], 'NOK')

    def test_end_to_end_submission_project_activities_flag_indicator_and_detail_modal(self):
        form = DynamicForm.objects.create(
            company_id=1,
            form_name='End-to-End Checklist',
            project_ids=[self.project.id],
            form_schema={
                'columns': ['Block 01', 'Block 02'],
                'sections': [
                    {
                        'name': 'Array Block',
                        'rows': [
                            {'id': 'cp_a', 'name': 'Item Clean', 'type': 'visual', 'unit': 'Nos', 'flag_value': 'NOK', 'flag_condition': 'exact'},
                        ],
                    },
                    {
                        'name': 'Inverter Block',
                        'rows': [
                            {'id': 'cp_b', 'name': 'Winding Temp', 'type': 'number', 'unit': 'deg C', 'flag_value': '14', 'flag_condition': '>='},
                            {'id': 'cp_c', 'name': 'Disabled Check', 'type': 'number', 'unit': 'V', 'flag_value': '5', 'flag_condition': 'none'},
                        ],
                    },
                ],
                'flags': [
                    {'checkpoint_id': 'cp_a', 'section': 'Array Block', 'question': 'Item Clean', 'question_type': 'visual', 'unit': 'Nos', 'operator': 'equals', 'value': 'NOK'},
                    {'checkpoint_id': 'cp_b', 'section': 'Inverter Block', 'question': 'Winding Temp', 'question_type': 'number', 'unit': 'deg C', 'operator': '>=', 'value': '14'},
                ],
            },
            is_active=1,
        )

        proj_act = ProjectActivity.objects.create(
            company_id=1,
            project=self.project,
            activity=self.activity,
            form=form,
            assigned_employee=self.employee,
            frequency='Weekly',
        )

        inst_flagged = ProjectActivityInstance.objects.create(
            company_id=1,
            project_activity=proj_act,
            project=self.project,
            activity=self.activity,
            scheduled_date=date(2026, 5, 10),
            frequency='Weekly',
            assigned_employee=self.employee,
            status='In Progress',
        )
        inst_clean = ProjectActivityInstance.objects.create(
            company_id=1,
            project_activity=proj_act,
            project=self.project,
            activity=self.activity,
            scheduled_date=date(2026, 5, 17),
            frequency='Weekly',
            assigned_employee=self.employee,
            status='In Progress',
        )

        ProjectActivityPhoto.objects.create(
            instance=inst_flagged,
            photo_stage='Before',
            photo_file='activity_photos/sample.jpg',
            uploaded_by=self.employee,
        )

        # Submit flagged answers via existing mobile API without changing API contract
        api_client = Client()
        api_res = api_client.post(
            '/api/submit-activity-form',
            json.dumps({
                'emp_id': self.employee.id,
                'instance_id': inst_flagged.id,
                'submission_data': {
                    'sections': [
                        {'name': 'Array Block', 'rows': [{'id': 'cp_a', 'name': 'Item Clean', 'answers': {'Block 01': 'NOK', 'Block 02': 'OK'}}]},
                        {'name': 'Inverter Block', 'rows': [
                            {'id': 'cp_b', 'name': 'Winding Temp', 'answers': {'Block 01': '18', 'Block 02': '10'}},
                            {'id': 'cp_c', 'name': 'Disabled Check', 'answers': {'Block 01': '100'}},
                        ]},
                    ]
                },
            }),
            content_type='application/json',
        )
        self.assertEqual(api_res.status_code, 200, api_res.content.decode('utf-8'))
        self.assertTrue(api_res.json()['success'])

        # Submit clean answers for second occurrence
        api_res_clean = api_client.post(
            '/api/submit-activity-form',
            json.dumps({
                'emp_id': self.employee.id,
                'instance_id': inst_clean.id,
                'submission_data': {
                    'sections': [
                        {'name': 'Array Block', 'rows': [{'id': 'cp_a', 'name': 'Item Clean', 'answers': {'Block 01': 'OK'}}]},
                        {'name': 'Inverter Block', 'rows': [{'id': 'cp_b', 'name': 'Winding Temp', 'answers': {'Block 01': '12'}}]},
                    ]
                },
            }),
            content_type='application/json',
        )
        self.assertEqual(api_res_clean.status_code, 200, api_res_clean.content.decode('utf-8'))

        inst_flagged.refresh_from_db()
        inst_clean.refresh_from_db()
        self.assertTrue(inst_flagged.form_submission.is_flagged)
        self.assertFalse(inst_clean.form_submission.is_flagged)
        self.assertEqual(len(get_instance_flag_details(inst_flagged)), 2)
        self.assertEqual(len(get_instance_flag_details(inst_clean)), 0)

        # Verify Project Activities listing shows Flag 2 ONLY for flagged occurrence
        list_res = self.client.get(
            f'/admin/project-activities?project={self.project.id}&frequency=Weekly&from_date=2026-05-01&to_date=2026-05-31'
        )
        self.assertEqual(list_res.status_code, 200)
        list_html = list_res.content.decode('utf-8')
        self.assertIn(f'data-id="{inst_flagged.id}"', list_html)
        self.assertIn('Flag 2', list_html)
        self.assertNotIn('Flag 0', list_html)
        self.assertNotIn(f'view-flag-details-btn" data-id="{inst_clean.id}"', list_html)

        # Verify flagDetailsData JSON contains complete Flag Details fields
        self.assertIn('id="flagDetailsData"', list_html)
        json_start = list_html.find('id="flagDetailsData" type="application/json">') + len('id="flagDetailsData" type="application/json">')
        json_end = list_html.find('</script>', json_start)
        flag_map = json.loads(list_html[json_start:json_end])
        self.assertIn(str(inst_flagged.id), flag_map)
        self.assertNotIn(str(inst_clean.id), flag_map)
        entry = flag_map[str(inst_flagged.id)]
        self.assertEqual(entry['project_name'], 'Plant Alpha')
        self.assertEqual(entry['activity_name'], 'Array Inspection')
        self.assertEqual(entry['employee_name'], 'Test Technician')
        self.assertEqual(entry['total_flagged'], 2)
        self.assertEqual(entry['rows'][0]['condition'], 'Exact Match')
        self.assertEqual(entry['rows'][1]['condition'], '>= 14')
        self.assertEqual(entry['rows'][1]['employee_value'], '18')
        self.assertEqual(entry['rows'][1]['status'], 'Flag Triggered')

        # Verify Activity View modal for flagged occurrence: exact section order & table content
        modal_flagged_res = self.client.get(f'/admin/project-activities/instance/{inst_flagged.id}')
        self.assertEqual(modal_flagged_res.status_code, 200)
        modal_html = modal_flagged_res.content.decode('utf-8')

        pos_info = modal_html.find('Current Status')
        pos_photo = modal_html.find('Photo Evidence')
        pos_flagged = modal_html.find('Flagged Checkpoints')
        pos_answers = modal_html.find('Form Submission Answers')
        self.assertTrue(0 < pos_info < pos_photo < pos_flagged < pos_answers)

        flagged_section = modal_html[pos_flagged:pos_answers]
        self.assertIn('Item Clean', flagged_section)
        self.assertIn('Winding Temp', flagged_section)
        self.assertIn('Exact Match', flagged_section)
        self.assertIn('&gt;= 14', flagged_section.replace('>= 14', '&gt;= 14'))
        self.assertIn('Flagged', flagged_section)
        self.assertNotIn('Disabled Check', flagged_section)

        # Verify Activity View modal for clean occurrence displays empty state and preserves other sections
        modal_clean_res = self.client.get(f'/admin/project-activities/instance/{inst_clean.id}')
        self.assertEqual(modal_clean_res.status_code, 200)
        clean_html = modal_clean_res.content.decode('utf-8')
        c_photo = clean_html.find('Photo Evidence')
        c_flagged = clean_html.find('Flagged Checkpoints')
        c_answers = clean_html.find('Form Submission Answers')
        self.assertTrue(0 < c_photo < c_flagged < c_answers)
        self.assertIn('No flagged checkpoints found for this activity.', clean_html[c_flagged:c_answers])

    def test_custom_dropdown_and_unit_metadata_never_treated_as_flag_value(self):
        schema = {
            'columns': ['Block 01'],
            'sections': [{
                'name': 'Checks',
                'rows': [
                    {'id': 'd1', 'name': 'Battery Status', 'type': 'dropdown', 'unit': '', 'options': ['Passed', 'Needs Repair', 'Critical Failure'], 'flag_value': 'Critical Failure', 'flag_condition': 'exact'},
                    {'id': 'v1', 'name': 'Module Check', 'type': 'visual', 'unit': 'Nos', 'flag_value': 'NOK', 'flag_condition': 'exact'},
                    {'id': 'y1', 'name': 'Safety Lock', 'type': 'yes_no', 'unit': 'Nos', 'flag_value': 'No', 'flag_condition': 'exact'},
                ],
            }],
        }

        # Submitting Unit label 'Nos' must NOT trigger NOK or No
        flagged_unit, details_unit = evaluate_form_submission(schema, {
            'sections': [{
                'name': 'Checks',
                'rows': [
                    {'id': 'd1', 'name': 'Battery Status', 'answers': {'Block 01': 'Passed'}},
                    {'id': 'v1', 'name': 'Module Check', 'answers': {'Block 01': 'Nos'}},
                    {'id': 'y1', 'name': 'Safety Lock', 'answers': {'Block 01': 'Nos'}},
                ],
            }]
        })
        self.assertFalse(flagged_unit)
        self.assertEqual(details_unit, [])

        # Valid matching answers trigger exact configured flag values
        flagged_match, details_match = evaluate_form_submission(schema, {
            'sections': [{
                'name': 'Checks',
                'rows': [
                    {'id': 'd1', 'name': 'Battery Status', 'answers': {'Block 01': 'Critical Failure'}},
                    {'id': 'v1', 'name': 'Module Check', 'answers': {'Block 01': 'NOK'}},
                    {'id': 'y1', 'name': 'Safety Lock', 'answers': {'Block 01': 'Yes'}},
                ],
            }]
        })
        self.assertTrue(flagged_match)
        self.assertEqual(len(details_match), 2)
        self.assertEqual({d['checkpoint'] for d in details_match}, {'Battery Status', 'Module Check'})
        self.assertEqual(details_match[0]['condition'], 'Exact Match')


class ActivityFormDisplayAndSubmissionsListingTests(TestCase):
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
            site_name='Solar Test Site',
            site_address='Plot 99',
            company_id=1,
        )
        self.emp_1 = Employee.objects.create(
            name='Ramesh Kulkarni',
            app_username='ramesh.k',
            app_password='pwd',
            email='ramesh@solarpro.local',
            company_id=1,
            status='active',
        )
        self.emp_2 = Employee.objects.create(
            name='Suresh Verma',
            app_username='suresh.v',
            app_password='pwd',
            email='suresh@solarpro.local',
            company_id=2,  # Intentionally differs from project company_id=1 to test visibility
            status='active',
        )
        self.project_1 = Project.objects.create(
            project_name='Solar test 2',
            client_name='Client Two',
            site_id=self.site.id,
            site_manager=self.emp_1.id,
            field_staff=[self.emp_1.id, self.emp_2.id],
            start_date=date(2026, 11, 1),
            end_date=date(2026, 12, 31),
            company_id=1,
        )
        self.project_2 = Project.objects.create(
            project_name='Solar test 3',
            client_name='Client Three',
            site_id=self.site.id,
            site_manager=self.emp_2.id,
            field_staff=[self.emp_2.id],
            start_date=date(2026, 11, 1),
            end_date=date(2026, 12, 31),
            company_id=1,
        )

        self.matrix_schema = {
            'columns': ['Block 01', 'Block 02', 'Block 03', 'Block 04', 'Remark'],
            'sections': [
                {
                    'name': '1. PV Block',
                    'rows': [
                        {
                            'id': 'cp_1_1',
                            'name': 'Modules Cleaned',
                            'type': 'visual',
                            'unit': 'Nos',
                            'flag_value': 'NOK',
                            'flag_condition': 'equals',
                        },
                        {
                            'id': 'cp_1_2',
                            'name': 'Area of Vegetation',
                            'type': 'visual',
                            'unit': 'STN',
                            'flag_value': 'NOK',
                            'flag_condition': 'equals',
                        },
                    ],
                },
                {
                    'name': '2. Structure',
                    'rows': [
                        {
                            'id': 'cp_2_1',
                            'name': 'Check Missing or damaged Modules.',
                            'type': 'visual',
                            'unit': 'Nos',
                            'flag_value': 'NOK',
                            'flag_condition': 'equals',
                        },
                        {
                            'id': 'cp_2_2',
                            'name': 'Check Any loose or hanging cables.',
                            'type': 'visual',
                            'unit': 'Nos',
                            'flag_value': 'NOK',
                            'flag_condition': 'equals',
                        },
                    ],
                },
                {
                    'name': '3. Power Transformer',
                    'rows': [
                        {
                            'id': 'cp_3_1',
                            'name': 'Check visual inspection.',
                            'type': 'visual',
                            'unit': 'OK / NOK',
                            'flag_value': 'NOK',
                            'flag_condition': 'equals',
                        },
                        {
                            'id': 'cp_3_2',
                            'name': 'Check Winding Temp',
                            'type': 'number',
                            'unit': 'deg C',
                            'flag_value': '70',
                            'flag_condition': '>=',
                        },
                    ],
                },
            ],
        }

        self.matrix_form = DynamicForm.objects.create(
            company_id=1,
            form_name='daily check list',
            project_ids=[self.project_1.id, self.project_2.id],
            form_schema=self.matrix_schema,
            is_active=1,
        )
        self.standalone_form = DynamicForm.objects.create(
            company_id=1,
            form_name='Standalone Safety Form',
            project_ids=[self.project_1.id],
            form_schema={
                'columns': ['Status', 'Notes'],
                'sections': [{
                    'name': 'PPE Check',
                    'rows': [{'id': 'ppe_1', 'name': 'Helmet Worn', 'type': 'ok_nok', 'unit': ''}],
                }],
            },
            is_active=1,
        )

        self.activity_cleaning = ActivityMaster.objects.create(
            activity_title='Solar Panel Cleaning',
            activity_category='Cleaning',
            default_frequency='Daily',
            form=self.matrix_form,
            status='active',
            company_id=1,
        )
        self.pa_1 = ProjectActivity.objects.create(
            project=self.project_1,
            activity=self.activity_cleaning,
            form=self.matrix_form,
            assigned_employee=self.emp_1,
            frequency='Daily',
            company_id=1,
        )
        # ProjectActivity with form=None while ActivityMaster.form IS set
        self.pa_2 = ProjectActivity.objects.create(
            project=self.project_2,
            activity=self.activity_cleaning,
            form=None,
            assigned_employee=self.emp_2,
            frequency='Daily',
            company_id=1,
        )

        self.inst_1 = ProjectActivityInstance.objects.create(
            company_id=1,
            project_activity=self.pa_1,
            project=self.project_1,
            activity=self.activity_cleaning,
            scheduled_date=date(2026, 11, 30),
            frequency='Daily',
            assigned_employee=self.emp_1,
            status='In Progress',
        )
        self.inst_2 = ProjectActivityInstance.objects.create(
            company_id=1,
            project_activity=self.pa_2,
            project=self.project_2,
            activity=self.activity_cleaning,
            scheduled_date=date(2026, 12, 1),
            frequency='Daily',
            assigned_employee=self.emp_2,
            status='In Progress',
        )
        ProjectActivityPhoto.objects.create(
            instance=self.inst_1,
            photo_stage='Before',
            photo_file='activity_photos/test_before.jpg',
            uploaded_by=self.emp_1,
            latitude='18.5204',
            longitude='73.8567',
        )
        ProjectActivityPhoto.objects.create(
            instance=self.inst_1,
            photo_stage='After',
            photo_file='activity_photos/test_after.jpg',
            uploaded_by=self.emp_1,
            latitude='18.5204',
            longitude='73.8567',
        )

    def test_mobile_matrix_submission_renders_structured_layout_and_appears_in_form_submissions(self):
        api_client = Client()
        payload = {
            'emp_id': self.emp_1.id,
            'instance_id': self.inst_1.id,
            'submission_data': {
                'columns': ['Block 01', 'Block 02', 'Block 03', 'Block 04', 'Remark'],
                'sections': [
                    {
                        'name': '1. PV Block',
                        'rows': [
                            {
                                'id': 'cp_1_1',
                                'name': 'Modules Cleaned',
                                'type': 'visual',
                                'unit': 'Nos',
                                'answers': {'Remark': '', 'Block 01': '12', 'Block 02': '12', 'Block 03': '12', 'Block 04': '12'},
                            },
                            {
                                'id': 'cp_1_2',
                                'name': 'Area of Vegetation',
                                'type': 'visual',
                                'unit': 'STN',
                                'answers': {'Remark': 'Cleared', 'Block 01': '24', 'Block 02': '24'},
                            },
                        ],
                    },
                    {
                        'name': '2. Structure',
                        'rows': [
                            {
                                'id': 'cp_2_1',
                                'name': 'Check Missing or damaged Modules.',
                                'type': 'visual',
                                'unit': 'Nos',
                                'answers': {'Remark': '', 'Block 01': '21', 'Block 02': '16'},
                            },
                            {
                                'id': 'cp_2_2',
                                'name': 'Check Any loose or hanging cables.',
                                'type': 'visual',
                                'unit': 'Nos',
                                'answers': {'Remark': '', 'Block 01': '54', 'Block 02': '54'},
                            },
                        ],
                    },
                    {
                        'name': '3. Power Transformer',
                        'rows': [
                            {
                                'id': 'cp_3_1',
                                'name': 'Check visual inspection.',
                                'type': 'visual',
                                'unit': 'OK / NOK',
                                'answers': {'Remark': '', 'Block 01': 'OK', 'Block 02': 'OK', 'Block 03': 'NOK', 'Block 04': 'NOK'},
                            },
                            {
                                'id': 'cp_3_2',
                                'name': 'Check Winding Temp',
                                'type': 'number',
                                'unit': 'deg C',
                                'answers': {'Block 01': '62', 'Block 02': '64'},
                            },
                        ],
                    },
                ],
            },
        }

        # 1. Submit via Mobile App API and confirm exact API contract preserved
        res_api = api_client.post('/api/submit-activity-form', json.dumps(payload), content_type='application/json')
        self.assertEqual(res_api.status_code, 200)
        res_json = res_api.json()
        self.assertTrue(res_json['success'])
        self.assertIn('submission_id', res_json)
        self.assertIn('validation_result', res_json)
        sub_id = res_json['submission_id']
        self.assertIsNotNone(sub_id)

        # Verify repeated submission on same instance updates existing FormSubmission without creating duplicates
        res_repeat = api_client.post('/api/submit-activity-form', json.dumps(payload), content_type='application/json')
        self.assertEqual(res_repeat.status_code, 200)
        self.assertEqual(res_repeat.json()['submission_id'], sub_id)
        self.assertEqual(FormSubmission.objects.filter(id=sub_id).count(), 1)
        self.assertEqual(FormSubmission.objects.filter(form_id=self.matrix_form.id, emp_id=self.emp_1.id).count(), 1)

        # Verify /api/get-activity-instance-detail preserves original mobile API contract
        detail_api_res = api_client.get(f'/api/get-activity-instance-detail?emp_id={self.emp_1.id}&instance_id={self.inst_1.id}')
        self.assertEqual(detail_api_res.status_code, 200)
        self.assertTrue(detail_api_res.json()['success'])
        self.assertEqual(detail_api_res.json()['data']['id'], self.inst_1.id)

        # 2. Open Project Activity detail modal in Admin & verify structured display (no raw JSON)
        modal_res = self.client.get(f'/admin/project-activities/instance/{self.inst_1.id}')
        self.assertEqual(modal_res.status_code, 200)
        modal_html = modal_res.content.decode('utf-8')

        pos_flag = modal_html.find('Flagged Checkpoints')
        pos_ans = modal_html.find('Form Submission Answers')
        self.assertTrue(0 < pos_flag < pos_ans)

        # Flagged Checkpoints rendered above Form Submission Answers without duplicating Flagged Checkpoints table
        flagged_html = modal_html[pos_flag:pos_ans]
        answers_html = modal_html[pos_ans:]
        self.assertIn('Check visual inspection.', flagged_html)
        self.assertIn('Exact Match', flagged_html)
        self.assertNotIn('Admin Configured Flag Value', answers_html)

        # Structured form sections, checkpoints, check types, units, and column-wise answers
        self.assertIn('Form: daily check list', modal_html)
        self.assertIn('Section 1: 1. PV Block', answers_html)
        self.assertIn('Section 2: 2. Structure', answers_html)
        self.assertIn('Section 3: 3. Power Transformer', answers_html)
        self.assertIn('Modules Cleaned', answers_html)
        self.assertIn('Area of Vegetation', answers_html)
        self.assertIn('Visual Check', answers_html)
        self.assertIn('Number', answers_html)
        self.assertIn('Nos', answers_html)
        self.assertIn('STN', answers_html)
        self.assertIn('deg C', answers_html)
        self.assertIn('Block 01:', answers_html)
        self.assertIn('Cleared', answers_html)
        self.assertIn('NOK', answers_html)

        # Must NEVER expose raw Python dicts/lists/internal schema keys
        self.assertNotIn("{'Remark':", answers_html)
        self.assertNotIn("['Block 01'", answers_html)
        self.assertNotIn('cp_1_1', answers_html)
        self.assertNotIn('<th>Field / Item</th>', answers_html)

        # 3. Open Admin -> Form Submissions & verify Activity submission appears with full associations
        list_res = self.client.get('/admin/form-submissions')
        self.assertEqual(list_res.status_code, 200)
        list_html = list_res.content.decode('utf-8')
        self.assertIn('daily check list', list_html)
        self.assertIn('Solar test 2', list_html)
        self.assertIn('Solar Panel Cleaning', list_html)
        self.assertIn(f'Instance #{self.inst_1.id}', list_html)
        self.assertIn('Ramesh Kulkarni', list_html)
        self.assertIn('In Progress', list_html)
        self.assertIn('Before (1)', list_html)
        self.assertIn('After (1)', list_html)
        self.assertIn('GPS', list_html)

        # 4. Open submission in Admin -> Form Submissions view page & verify same structured layout + valid JS JSON
        sub_view_res = self.client.get(f'/admin/form-submissions/{sub_id}/edit')
        self.assertEqual(sub_view_res.status_code, 200)
        sub_html = sub_view_res.content.decode('utf-8')
        self.assertIn('Solar test 2', sub_html)
        self.assertIn('Solar Panel Cleaning', sub_html)
        self.assertIn('Ramesh Kulkarni', sub_html)
        self.assertIn('Section 1: 1. PV Block', sub_html)
        self.assertIn('Modules Cleaned', sub_html)
        self.assertIn('Visual Check', sub_html)
        self.assertIn('Before: 1', sub_html)
        self.assertIn('After: 1', sub_html)
        self.assertIn('const existingAnswers = {"columns":', sub_html)

    def test_reconciles_unlinked_activity_submission_and_preserves_standalone_submissions_without_duplicates(self):
        # Simulate an instance submitted earlier without FormSubmission link (e.g., ProjectActivity.form=None, ActivityMaster.form=matrix_form)
        self.inst_2.submission_data = {
            'columns': ['Block 01', 'Block 02', 'Block 03', 'Block 04', 'Remark'],
            'sections': [{
                'name': '1. PV Block',
                'rows': [{'id': 'cp_1_1', 'name': 'Modules Cleaned', 'answers': {'Block 01': '99'}}],
            }],
        }
        self.inst_2.submitted_by = self.emp_2
        self.inst_2.status = 'Completed'
        self.inst_2.save()

        # Also submit an ordinary standalone DynamicForm submission via /api/submit-form
        api_client = Client()
        standalone_res = api_client.post('/api/submit-form', json.dumps({
            'emp_id': self.emp_1.id,
            'form_id': self.standalone_form.id,
            'project_id': self.project_1.id,
            'submission_data': {
                'sections': [{
                    'name': 'PPE Check',
                    'rows': [{'id': 'ppe_1', 'name': 'Helmet Worn', 'answers': {'Status': 'OK', 'Notes': 'Verified'}}],
                }],
            },
        }), content_type='application/json')
        self.assertEqual(standalone_res.status_code, 201)

        # Load Form Submissions twice to verify reconciliation creates exactly 1 FormSubmission and zero duplicates
        res1 = self.client.get('/admin/form-submissions')
        self.assertEqual(res1.status_code, 200)
        res2 = self.client.get('/admin/form-submissions')
        self.assertEqual(res2.status_code, 200)

        self.inst_2.refresh_from_db()
        self.assertIsNotNone(self.inst_2.form_submission_id)
        self.assertEqual(FormSubmission.objects.filter(form_id=self.matrix_form.id, emp_id=self.emp_2.id).count(), 1)

        html2 = res2.content.decode('utf-8')
        # Both reconciled activity submission (even with emp_2.company_id=2) and standalone submission appear accurately
        self.assertIn('Suresh Verma', html2)
        self.assertIn('Solar test 3', html2)
        self.assertIn('Completed', html2)
        self.assertIn('Standalone Safety Form', html2)
        self.assertIn('Ramesh Kulkarni', html2)

        # Verify inst_2 formatted answers do not mix with inst_1 or other employees
        modal2 = self.client.get(f'/admin/project-activities/instance/{self.inst_2.id}')
        self.assertEqual(modal2.status_code, 200)
        modal2_html = modal2.content.decode('utf-8')
        self.assertIn('99', modal2_html)
        self.assertNotIn('Cleared', modal2_html)

    def test_formatter_handles_unanswered_and_flat_submissions_without_inventing_values(self):
        # Empty submission_data -> has_answers False (does not show full schema as answers)
        empty_fmt = format_submission_answers(self.matrix_schema, {}, 'daily check list')
        self.assertFalse(empty_fmt['has_answers'])

        # Partial submission leaves unanswered cells as empty / '—' without inventing flag_value
        partial_fmt = format_submission_answers(
            self.matrix_schema,
            {
                'sections': [{
                    'name': '1. PV Block',
                    'rows': [{'id': 'cp_1_1', 'name': 'Modules Cleaned', 'answers': {'Block 01': '10', 'Remark': ''}}],
                }],
            },
            'daily check list',
        )
        self.assertTrue(partial_fmt['has_answers'])
        self.assertTrue(partial_fmt['is_structured'])
        row_1 = partial_fmt['sections'][0]['rows'][0]
        row_2 = partial_fmt['sections'][0]['rows'][1]
        self.assertEqual(row_1['answer_text'], 'Block 01: 10')
        self.assertFalse(row_2['has_answer'])
        self.assertEqual(row_2['answer_text'], '—')

        # Flat submission when no matching section schema exists
        flat_fmt = format_submission_answers({}, {'Voltage': 230, 'Reading 1': 'Normal'}, 'Battery Form')
        self.assertTrue(flat_fmt['has_answers'])
        self.assertFalse(flat_fmt['is_structured'])
        self.assertEqual([(r['label'], r['value']) for r in flat_fmt['flat_rows']], [('Voltage', '230'), ('Reading 1', 'Normal')])

