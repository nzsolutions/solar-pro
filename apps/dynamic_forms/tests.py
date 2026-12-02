import json
from datetime import date
from django.test import TestCase, Client
from apps.dynamic_forms.flag_service import evaluate_form_submission, get_instance_flag_details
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
