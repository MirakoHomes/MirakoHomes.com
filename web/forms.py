# your_app/forms.py
from django import forms
from datetime import date
from .models.users.UserProfile import PropertyBooking


class RatingForm(forms.Form):
    score = forms.ChoiceField(choices=[(i, i) for i in range(1, 6)], label='Rate (1-5)')

class BlogReportForm(forms.Form):
    reason = forms.CharField(widget=forms.Textarea, required=False, label='Reason for reporting')

class PropertyReportForm(forms.Form):
    reason = forms.CharField(widget=forms.Textarea, required=False, label='Reason for reporting')
    
    



class PropertyBookingForm(forms.ModelForm):
    class Meta:
        model = PropertyBooking
        fields = [
            'first_name', 'last_name', 'email', 'phone',
            'property_location', 'preferred_date', 'preferred_time',
            'booking_type', 'additional_notes'
        ]
        widgets = {
            'first_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter your first name',
                'required': True
            }),
            'last_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter your last name',
                'required': True
            }),
            'email': forms.EmailInput(attrs={
                'class': 'form-control',
                'placeholder': 'your.email@example.com',
                'required': True
            }),
            'phone': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': '+254712345678',
                'required': True
            }),
            'property_location': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., Kileleshwa, Nairobi',
                'required': True
            }),
            'preferred_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date',
                'required': True
            }),
            'preferred_time': forms.TimeInput(attrs={
                'class': 'form-control',
                'type': 'time',
                'required': True
            }),
            'booking_type': forms.Select(attrs={
                'class': 'form-select',
                'required': True
            }),
            'additional_notes': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Any specific requirements or questions?'
            }),
        }
    
    def clean_preferred_date(self):
        preferred_date = self.cleaned_data.get('preferred_date')
        if preferred_date and preferred_date < date.today():
            raise forms.ValidationError("Please select a future date.")
        return preferred_date
    
    def clean_phone(self):
        phone = self.cleaned_data.get('phone')
        # Basic phone validation
        if phone and not phone.startswith(('+254', '0')):
            raise forms.ValidationError("Please enter a valid Kenyan phone number.")
        return phone
