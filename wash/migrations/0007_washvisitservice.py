from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('wash', '0006_ticket_adjustments')]
    operations = [
        migrations.CreateModel(
            name='WashVisitService',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('price', models.DecimalField(decimal_places=0, max_digits=12)),
                ('list_price', models.DecimalField(decimal_places=0, max_digits=12)),
                ('service', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='wash.service')),
                ('visit', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='service_lines', to='wash.washvisit')),
            ],
            options={'ordering': ['id']},
        ),
    ]
