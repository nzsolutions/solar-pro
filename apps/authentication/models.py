from django.db import models


class AdminUser(models.Model):
    id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=255, blank=True, default='')
    email = models.CharField(max_length=255, unique=True)
    password = models.CharField(max_length=255)
    company_id = models.IntegerField(null=True, blank=True, default=1)
    is_admin = models.IntegerField(default=1)
    is_super_admin = models.BooleanField(default=False)
    status = models.CharField(max_length=20, default='active')
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        db_table = 'admin_user'
        managed = True

    def __str__(self):
        return self.email
