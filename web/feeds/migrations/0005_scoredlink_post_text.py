from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('feeds', '0004_alter_scoredlink_last_seen_at'),
    ]

    operations = [
        migrations.AddField(
            model_name='scoredlink',
            name='post_text',
            field=models.TextField(blank=True, default=''),
        ),
    ]
