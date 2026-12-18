"""
URL configuration for backend project.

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
from django.contrib import admin
from django.urls import path
from store import views
from store import payments

urlpatterns = [
    path("api/checkout/", payments.create_checkout, name="create_checkout"),
    path("api/stripe/webhook/", payments.stripe_webhook, name="stripe_webhook"),
    path("checkout/success/", payments.checkout_success, name="checkout_success"),
    path("api/checkout/status/", payments.checkout_status, name="checkout_status"),
    path('admin/', admin.site.urls),
    path("register/", views.register, name="register"),
    path("login/", views.login_view, name="login"),
    path("", views.home, name="home"),
    path("logout/", views.logout_view, name="logout"),
    path("verify-email/", views.verify_email, name="verify_email"),


]
