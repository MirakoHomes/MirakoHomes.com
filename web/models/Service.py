from django.db import models


class Service(models.Model):
    service_name = models.CharField(max_length=255, help_text="Enter the name of the service.")
    service_description = models.TextField(help_text="Enter a description of the service.")
    svg_icon = models.CharField(max_length=100, help_text="Enter the SVG icon name (e.g., 'dollar-sign') for use in <i data-feather='(Service.svg_icon)'></i>.")
    created_at = models.DateTimeField(auto_now_add=True, help_text="Date when the Service was created.")
    updated_at = models.DateTimeField(auto_now=True, help_text="Date when the Service was last updated.")
    def __str__(self):
        return self.service_name

