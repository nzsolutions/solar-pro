import mimetypes
import os
from pathlib import Path
from django.conf import settings
from django.http import FileResponse, Http404, HttpResponseForbidden
from apps.authentication.tenant import get_session_company_id, is_company_active


def _file_belongs_to_company(rel_path, company_id):
    """
    Verifies whether the requested media file path belongs to the given company_id.
    Checks company-prefixed paths and database ownership across all file-storing models.
    """
    norm_path = rel_path.replace('\\', '/').lstrip('/')
    parts = norm_path.split('/')
    if parts and parts[0].startswith('company_'):
        try:
            path_cid = int(parts[0].split('_', 1)[1])
            return path_cid == company_id
        except (IndexError, ValueError):
            pass

    from apps.operations.models import Project, ProjectDocument, ProjectActivityPhoto, ProjectActivityIssue
    from apps.expenses.models import Expense
    from apps.dynamic_forms.models import FormSubmission
    from apps.employees.models import Employee
    from apps.masters.models import LeaveRequest
    from apps.superadmin.models import Company

    # Check Company logo
    if Company.objects.filter(id=company_id, logo__icontains=norm_path).exists():
        return True

    # Check Project agreement documents
    if Project.objects.filter(company_id=company_id, agreement_document__icontains=norm_path).exists():
        return True

    # Check ProjectDocument
    own_project_ids = Project.objects.filter(company_id=company_id).values_list('id', flat=True)
    if ProjectDocument.objects.filter(project_id__in=own_project_ids, file__icontains=norm_path).exists():
        return True

    # Check ProjectActivityPhoto & ProjectActivityIssue
    if ProjectActivityPhoto.objects.filter(instance__company_id=company_id, photo_file__icontains=norm_path).exists():
        return True
    if ProjectActivityIssue.objects.filter(instance__company_id=company_id, supporting_photo__icontains=norm_path).exists():
        return True

    # Check Expense receipts
    if Expense.objects.filter(company_id=company_id, image__icontains=norm_path).exists():
        return True

    # Check LeaveRequest attachments
    if LeaveRequest.objects.filter(company_id=company_id, attachment__icontains=norm_path).exists():
        return True

    # Check Employee documents JSON
    for emp in Employee.objects.filter(company_id=company_id).only('documents'):
        if norm_path in str(emp.documents or ''):
            return True

    # Check FormSubmission submission_data JSON
    for sub in FormSubmission.objects.filter(company_id=company_id).only('submission_data'):
        if norm_path in str(sub.submission_data or ''):
            return True

    return False


def protected_media_serve(request, file_path):
    """
    Serves uploaded media files only to authenticated users whose company owns the file
    (or to Super Admin). Prevents cross-company media/document access.
    """
    user_id = request.session.get('user_id')
    if not user_id:
        return HttpResponseForbidden('Authentication required to access media files.')

    if not request.session.get('is_super_admin'):
        company_id = get_session_company_id(request)
        if not company_id or not is_company_active(company_id):
            return HttpResponseForbidden('Active company session required.')
        if not _file_belongs_to_company(file_path, company_id):
            return HttpResponseForbidden('Access denied: file does not belong to your company.')

    media_root = Path(settings.MEDIA_ROOT).resolve()
    target_path = (media_root / file_path).resolve()
    if not str(target_path).startswith(str(media_root)) or not target_path.is_file():
        raise Http404('File not found.')

    content_type, _ = mimetypes.guess_type(str(target_path))
    return FileResponse(open(target_path, 'rb'), content_type=content_type or 'application/octet-stream')
