from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('pricing', '0003_quote_tariff_details_and_model_version'),
    ]

    operations = [
        migrations.AddField(
            model_name='quote',
            name='is_manual',
            field=models.BooleanField(default=False),
        ),
    ]
