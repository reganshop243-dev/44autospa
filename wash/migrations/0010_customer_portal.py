# Customer portal accounts, one-time claims and pickup requests.
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('wash', '0009_syncconflict'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CustomerPortalAccount',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('password_hash', models.CharField(max_length=256)),
                ('active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('last_login', models.DateTimeField(blank=True, null=True)),
                ('customer', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='portal_account', to='wash.customer')),
            ],
        ),
        migrations.CreateModel(
            name='CustomerPortalClaim',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('sync_id', models.UUIDField(db_index=True, default=uuid.uuid4, editable=False, unique=True)),
                ('sync_origin', models.CharField(blank=True, default='', max_length=64)),
                ('sync_updated_at', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('code_hash', models.CharField(max_length=256)),
                ('expires_at', models.DateTimeField()),
                ('used_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('customer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='portal_claims', to='wash.customer')),
                ('visit', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='portal_claim', to='wash.washvisit')),
            ],
        ),
        migrations.CreateModel(
            name='CustomerPickupRequest',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('sync_id', models.UUIDField(db_index=True, default=uuid.uuid4, editable=False, unique=True)),
                ('sync_origin', models.CharField(blank=True, default='', max_length=64)),
                ('sync_updated_at', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('pickup_address', models.TextField()),
                ('contact_phone', models.CharField(max_length=30)),
                ('notes', models.TextField(blank=True)),
                ('status', models.CharField(choices=[('NEW', 'New request'), ('CONTACTED', 'Customer contacted'), ('COLLECTED', 'Vehicle collected'), ('CANCELLED', 'Cancelled')], default='NEW', max_length=12)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('handled_at', models.DateTimeField(blank=True, null=True)),
                ('customer', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='pickup_requests', to='wash.customer')),
                ('handled_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                ('vehicle', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='pickup_requests', to='wash.vehicle')),
            ],
        ),
    ]
