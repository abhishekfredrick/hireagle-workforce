from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('integrations', '0001_initial_integration_config_and_sync_log'),
    ]

    operations = [
        migrations.AddField(
            model_name='integrationconfig',
            name='credentials_encrypted',
            field=models.TextField(
                blank=True,
                default='',
                help_text='Fernet-encrypted JSON blob of all provider credentials. Always preferred over credentials_json.',
            ),
        ),
    ]
