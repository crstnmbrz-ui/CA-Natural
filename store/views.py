import random


from django.shortcuts import render, redirect
from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.core.mail import send_mail
from .forms import RegisterForm
from .models import EmailVerification
from .catalog import CATALOG
from django.templatetags.static import static
from django.views.decorators.csrf import ensure_csrf_cookie




def register(request):
    if request.method == "POST":
        form = RegisterForm(request.POST)

        if form.is_valid():
            user = form.save()
            user.is_active = False
            user.save()


            code = str(random.randint(100000, 999999))

            EmailVerification.objects.create(
                user=user,
                code=code
            )

            send_mail(
                "Email Verification Code",
                f"Your verification code is: {code}",
                "noreply@tutienda.com",
                [user.email],
            )

            print("EMAIL SENT")
            print("VERIDICATION CODE:", code)

            request.session["verification_user"] = user.id

            return redirect("/verify-email/")

    else:
        form = RegisterForm()

    return render(request, "store/register.html", {"form": form})

def verify_email(request):
    user_id = request.session.get("verification_user")

    if not user_id:
        return redirect("/register/")

    verification = EmailVerification.objects.get(user_id=user_id)

    if request.method == "POST":
        code = request.POST.get("code")

        if code == verification.code:
            verification.verified = True
            verification.save()

            user = verification.user
            login(request, user)

            del request.session["verification_user"]

            return redirect("/")

        else:
            return render(
                request,
                "store/verify_email.html",
                {"error": "Invalid verification code."}
            )


    return render(request, "store/verify_email.html")


def login_view(request):
    if request.method == "POST":
        form = AuthenticationForm(request, data=request.POST)

        if form.is_valid():
            user = form.get_user()
            login(request, user)
            return redirect("/")

    else:
        form = AuthenticationForm()

    return render(request, "store/login.html", {"form": form})

@ensure_csrf_cookie
def home(request):
    catalog = {sku: {**product, "image": static(product["image"])} for sku, product in CATALOG.items()}
    return render(request, "index.html", {"checkout_catalog": catalog})

def logout_view(request):
    logout(request)
    return redirect("/")

