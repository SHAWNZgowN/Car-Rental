from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rentals", "0017_car_rentals_car_brand_idx_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="car",
            name="slug",
            field=models.SlugField(blank=True, max_length=140, null=True),
        ),
    ]
