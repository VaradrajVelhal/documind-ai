from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _


class User(AbstractUser):
    """Custom user model extending AbstractUser with a unique email field."""

    email = models.EmailField(_('email address'), unique=True)
