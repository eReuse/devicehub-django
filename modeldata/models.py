from django.db import models

from modeldata.sources import model_key


class ModelData(models.Model):
    """What a public external source says about a product MODEL (never about a unit).

    Filled by ``manage.py refresh_model_data`` (run by cron, or by hand). Issuing a passport only reads
    this table: no external API is called while issuing. The data is public and the same for every
    institution, so rows are not owned by one.
    """

    class Source(models.TextChoices):
        EPREL = "eprel", "EPREL"
        ENDOFLIFE = "endoflife", "endoflife.date"
        ENERGYSTAR = "energystar", "ENERGY STAR"

    class Status(models.TextChoices):
        OK = "ok", "Found"
        NOT_FOUND = "not_found", "Not found"
        ERROR = "error", "Error"

    # normalised with sources.model_key, so "Fairphone B.V."/"FP5" and "fairphone"/"fp5" are one model
    manufacturer = models.CharField(max_length=255)
    model = models.CharField(max_length=255)
    source = models.CharField(max_length=16, choices=Source.choices)
    # the record in the source: EPREL registration number (set by an operator), endoflife.date product#cycle,
    # ENERGY STAR unique id
    reference = models.CharField(max_length=255, blank=True, default="")
    data = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.NOT_FOUND)
    error = models.CharField(max_length=500, blank=True, default="")
    fetched_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["manufacturer", "model", "source"], name="modeldata_unique_model_source"),
        ]

    def __str__(self):
        return f"{self.manufacturer} {self.model} [{self.source}: {self.status}]"

    @classmethod
    def for_model(cls, manufacturer, model):
        """{source: data} of what was found for a model, for the passport builder."""
        m, n = model_key(manufacturer, model)
        return {r.source: r.data for r in cls.objects.filter(manufacturer=m, model=n, status=cls.Status.OK)}
