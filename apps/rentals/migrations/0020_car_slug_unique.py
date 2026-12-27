from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rentals", "0019_backfill_car_slugs"),
    ]

    operations = [
        migrations.AlterField(
            model_name="car",
            name="slug",
            field=models.SlugField(blank=True, max_length=140, unique=True),
        ),
    ]
