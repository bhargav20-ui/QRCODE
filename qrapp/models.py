import uuid

from django.db import models


class QRRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.UUIDField(db_index=True)
    created = models.DateTimeField(auto_now_add=True)
    name = models.CharField(max_length=255)
    target = models.URLField(max_length=2000)
    image = models.BinaryField()
    attachment = models.BinaryField(null=True)

    class Meta:
        ordering = ["-created"]
