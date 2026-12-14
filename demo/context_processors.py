def user_can_backup(user):
    return bool(
        user.is_authenticated and (
            user.is_staff or
            user.is_superuser or
            user.groups.filter(name__in=['developer', 'admin']).exists()
        )
    )


def developer_status(request):
    user = request.user
    is_dev = bool(
        user.is_authenticated and
        user.groups.filter(name='developer').exists()
    )
    can_manage = bool(user.is_authenticated and (user.is_superuser or is_dev))
    return {
        'is_developer': is_dev,
        'can_edit': can_manage,
        'can_delete': can_manage,
        'can_delete_all': is_dev,
        'can_backup': user_can_backup(user),
    }


def invigilator_public(request):
    url_name = getattr(getattr(request, 'resolver_match', None), 'url_name', '')
    is_invigilator_page = url_name in {'photo_upload_portal', 'upload_photo'}
    return {'invigilator_public': is_invigilator_page and not request.user.is_authenticated}
