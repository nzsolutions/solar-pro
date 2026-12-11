from django.db import migrations


DEFAULT_DYNAMIC_FIELD_TYPES = [
    'text', 'textarea', 'number', 'email', 'date', 'select', 'radio',
    'checkbox', 'file', 'image', 'boolean', 'short_text', 'long_text',
    'yes_no', 'dropdown', 'multiple_choice', 'time', 'photo_capture',
]


def seed_legacy_company(apps, schema_editor):
    Company = apps.get_model('superadmin', 'Company')
    CompanyDynamicFormSetting = apps.get_model('superadmin', 'CompanyDynamicFormSetting')
    DynamicForm = apps.get_model('dynamic_forms', 'DynamicForm')
    FormSubmission = apps.get_model('dynamic_forms', 'FormSubmission')

    # 1. Ensure Company id=1 exists for all legacy company_id=1 records
    company, _ = Company.objects.get_or_create(
        id=1,
        defaults={
            'name': 'SolarPro Default Company',
            'code': 'solarpro-default',
            'contact_person': 'Admin',
            'email': 'admin@solarpro.local',
            'status': 'active',
            'is_deleted': False,
        },
    )

    # 2. Ensure CompanyDynamicFormSetting exists for Company 1
    CompanyDynamicFormSetting.objects.get_or_create(
        company=company,
        defaults={
            'is_enabled': True,
            'allowed_field_types': list(DEFAULT_DYNAMIC_FIELD_TYPES),
        },
    )

    # 3. Preserve historical form schemas on existing FormSubmission records
    forms_map = {f.id: (f.form_schema, f.version) for f in DynamicForm.objects.all()}
    for sub in FormSubmission.objects.all():
        if not sub.form_schema_snapshot and sub.form_id in forms_map:
            schema, ver = forms_map[sub.form_id]
            sub.form_schema_snapshot = schema or {}
            sub.form_version = ver or 1
            sub.save(update_fields=['form_schema_snapshot', 'form_version'])


def reverse_seed(apps, schema_editor):
    # Safe no-op: never delete legacy company data on migration reverse
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('superadmin', '0001_initial'),
        ('dynamic_forms', '0003_dynamicform_source_template_id_and_more'),
        ('authentication', '0002_adminuser_is_super_admin_adminuser_name_and_more'),
        ('masters', '0008_accesscontrol_company_id_and_more'),
    ]

    operations = [
        migrations.RunPython(seed_legacy_company, reverse_seed),
    ]
