from django import template

register = template.Library()

@register.filter
def in_saved_properties(saved_properties, property_id):
    return property_id in saved_properties
