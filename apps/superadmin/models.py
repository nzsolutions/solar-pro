from django.db import models


ALL_PERMISSION_ACTIONS = ['view', 'create', 'edit', 'delete', 'export', 'approve', 'manage']

DEFAULT_DYNAMIC_FIELD_TYPES = [
    'text',
    'textarea',
    'number',
    'email',
    'date',
    'select',
    'radio',
    'checkbox',
    'file',
    'image',
    'boolean',
    # ActivityFormField types
    'short_text',
    'long_text',
    'yes_no',
    'dropdown',
    'multiple_choice',
    'time',
    'photo_capture',
]


class Company(models.Model):
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('inactive', 'Inactive'),
    ]

    id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=255, unique=True)
    code = models.SlugField(max_length=100, unique=True)
    logo = models.ImageField(upload_to='company_logos/', null=True, blank=True, max_length=500)
    contact_person = models.CharField(max_length=255, blank=True, default='')
    email = models.EmailField(max_length=255, blank=True, default='')
    phone = models.CharField(max_length=50, blank=True, default='')
    address = models.TextField(blank=True, default='')
    gst_number = models.CharField(max_length=50, null=True, blank=True)
    registration_number = models.CharField(max_length=100, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        db_table = 'companies'
        managed = True
        ordering = ['id']

    def __str__(self):
        return f"{self.name} ({self.code})"

    @property
    def is_active(self):
        return self.status == 'active' and not self.is_deleted


class CompanyModuleConfig(models.Model):
    """
    Super Admin configuration controlling which modules and actions
    are enabled for a specific company.
    """
    id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey(
        Company,
        on_delete=models.CASCADE,
        related_name='module_configs',
        db_column='company_id',
    )
    menu_key = models.CharField(max_length=100)
    is_enabled = models.BooleanField(default=True)
    allowed_actions = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        db_table = 'company_module_configs'
        managed = True
        unique_together = ('company', 'menu_key')

    def __str__(self):
        state = 'Enabled' if self.is_enabled else 'Disabled'
        return f"{self.company.code} - {self.menu_key} ({state})"


class CompanyDynamicFormSetting(models.Model):
    """
    Super Admin configuration controlling dynamic forms availability
    and allowed field types for each company.
    """
    id = models.BigAutoField(primary_key=True)
    company = models.OneToOneField(
        Company,
        on_delete=models.CASCADE,
        related_name='dynamic_form_setting',
        db_column='company_id',
    )
    is_enabled = models.BooleanField(default=True)
    allowed_field_types = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        db_table = 'company_dynamic_form_settings'
        managed = True

    def __str__(self):
        return f"DynamicFormSetting({self.company.code}, enabled={self.is_enabled})"


class GlobalFormTemplate(models.Model):
    """
    Reusable global dynamic form template managed by Super Admin.
    When assigned to a company, creates an independent copy in DynamicForm.
    """
    id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=255)
    description = models.TextField(null=True, blank=True)
    form_schema = models.JSONField(default=dict)
    version = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    created_by = models.CharField(max_length=255, default='Super Admin')
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        db_table = 'global_form_templates'
        managed = True
        ordering = ['-updated_at', '-id']

    def __str__(self):
        return f"{self.name} (v{self.version})"
