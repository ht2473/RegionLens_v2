from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('attest', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='issueddocument',
            name='receipt',
            field=models.BinaryField(null=True, verbose_name='подписанные сведения о выдаче'),
        ),
        migrations.AlterField(
            model_name='issueddocument',
            name='signature',
            field=models.BinaryField(verbose_name='подпись'),
        ),
    ]
