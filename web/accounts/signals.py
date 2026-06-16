from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.template.loader import render_to_string


@receiver(post_save, sender=get_user_model())
def send_welcome_email(sender, instance, created, **kwargs):
    if not created:
        return
    name = instance.get_full_name() or instance.username or "there"
    subject = "Welcome to LinkGnome beta"
    message = render_to_string("accounts/welcome_email.txt", {"name": name})
    send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [instance.email])
