"""
URL configuration for core project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from demo import views as demo_views

urlpatterns = [
    path('', include('demo.urls')),
]

if settings.DEBUG:
    from django.contrib.auth.decorators import login_not_required
    from django.contrib.staticfiles.views import serve as staticfiles_serve
    from django.views.static import serve as media_serve

    urlpatterns += [
        path('media/<path:path>', login_not_required(media_serve), {'document_root': settings.MEDIA_ROOT}),
        path('static/<path:path>', login_not_required(staticfiles_serve), {'insecure': True}),
    ]

urlpatterns += [
    path('<path:invalid_path>', demo_views.page_not_found),
]
