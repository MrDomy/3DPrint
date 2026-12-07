#!/bin/sh
set -eu

python manage.py migrate --noinput
python manage.py collectstatic --noinput

case "${LOAD_INITIAL_CATALOG:-false}" in
  true|True|TRUE|1|yes|YES)
    python - <<'EOF'
import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command
from catalog.models import Technology

if not Technology.objects.exists():
    call_command("loaddata", "initial_catalog")
EOF
    ;;
esac

if [ -n "${DJANGO_SUPERUSER_EMAIL:-}" ] && [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
  python - <<'EOF'
import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth import get_user_model

User = get_user_model()
email = os.environ["DJANGO_SUPERUSER_EMAIL"].strip().lower()
password = os.environ["DJANGO_SUPERUSER_PASSWORD"]
if not User.objects.filter(email__iexact=email).exists():
    User.objects.create_superuser(email=email, password=password)
EOF
fi

exec gunicorn config.wsgi:application \
  --bind 0.0.0.0:${PORT:-8000} \
  --workers "${GUNICORN_WORKERS:-3}" \
  --max-requests 1000 \
  --max-requests-jitter 50 \
  --timeout 120 \
  --access-logfile - \
  --error-logfile -
