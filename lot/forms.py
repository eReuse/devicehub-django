from django.utils.translation import gettext_lazy as _
from django.core.exceptions import ValidationError
from django.forms import formset_factory
from django import forms
from user.models import User
from lot.models import (
    Lot,
    LotTag,
    LotSubscription,
    Beneficiary,
    DonationOffer,
    Donor,
)


class LotsForm(forms.Form):
    lots = forms.ModelMultipleChoiceField(
        queryset=Lot.objects.none(),
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, **kwargs):
        institution = kwargs.pop("institution", None)
        super().__init__(*args, **kwargs)

        if institution:
            self.fields['lots'].queryset = Lot.objects.filter(
                owner=institution, archived=False
            )

        #grouping lots by their lot group for more readability
        self.grouped_lots = {}
        for lot in self.fields['lots'].queryset:
            group_name = lot.type.name if lot.type else "No group"
            if group_name not in self.grouped_lots:
                self.grouped_lots[group_name] = []
            self.grouped_lots[group_name].append(lot)

    def clean(self):
        self._lots = self.cleaned_data.get("lots")
        return self._lots

    def save(self, commit=True):
        if not commit:
            return

        for dev in self.devices:
            for lot in self._lots:
                lot.add(dev.id)
        return

    def remove(self):
        for dev in self.devices:
            for lot in self._lots:
                lot.remove(dev.id)
        return


class BeneficiaryForm(forms.Form):
    beneficiary = forms.CharField(label=_("Email"))

    def __init__(self, *args, **kwargs):
        self.shop = kwargs.pop("shop")
        self.lot_pk = kwargs.pop("lot_pk")
        self.devices = kwargs.pop("devices", [])
        super().__init__(*args, **kwargs)

    def clean(self):
        self._beneficiary = self.cleaned_data.get("beneficiary")
        self.ben = Beneficiary.objects.filter(
            lot_id=self.lot_pk,
            email=self._beneficiary
        ).first()
        return self._beneficiary

    def save(self, commit=True):
        if not commit:
            return

        if self.ben:
            self.ben.email = self._beneficiary
            self.ben.save()
        else:
            self.ben = Beneficiary.objects.create(
                email=self._beneficiary,
                lot_id=self.lot_pk,
                shop=self.shop
            )

            for dev in self.devices:
                self.ben.add(dev.id)
        return

    def remove(self):
        for dev in self.devices:
            self.ben.remove(dev.id)
        return


class LotSubscriptionForm(forms.Form):
    user = forms.CharField(label=_("Email"))
    type = forms.ChoiceField(
        choices=[
            ("circuit_manager", _("Circuit Manager")),
            ("shop", _("Shop")),
        ],
        required=True,
        widget=forms.RadioSelect(),
    )

    def __init__(self, *args, **kwargs):
        self.institution = kwargs.pop("institution")
        self.lot_pk = kwargs.pop("lot_pk")
        super().__init__(*args, **kwargs)

    def clean(self):
        self.form_user = self.cleaned_data.get("user")
        self._type = self.cleaned_data.get("type")

        self._user = User.objects.filter(email=self.form_user).first()
        if self._user and self._user.institution != self.institution:
            raise ValidationError(_("This user is from another institution"))

        existing = LotSubscription.objects.filter(
            user=self._user,
            lot_id=self.lot_pk,
        ).first()

        if existing:
            type_display = dict(self.fields["type"].choices).get(self._type, self._type)
            existing_display = existing.get_type_display()
            if existing.type == LotSubscription.Type[self._type.upper()]:
                raise ValidationError(
                    _("%(user) is already subscribed as %(type)s"),
                    params={"user": self._user, "type": type_display},
                )
            else:
                raise ValidationError(
                    _(
                        "%(user)s can't be a %(existing_type)s"
                        " and %(new_type)s at the same time"
                    ),
                    params={"user": self._user, "existing_type": existing_display, "new_type": type_display},
                )

        return

    def save(self, commit=True):
        if not commit:
            return

        if not self._user:
            self._user = User.objects.create_user(
                self.form_user,
                self.institution,
            )
            # TODO
            # self.send_email()

        if self._type == "circuit_manager":
            slot = LotSubscription.objects.filter(
                    user=self._user,
                    lot_id=self.lot_pk,
                    type=LotSubscription.Type.CIRCUIT_MANAGER

            )
            if slot:
                return

            LotSubscription.objects.create(
                user=self._user,
                lot_id=self.lot_pk,
                type=LotSubscription.Type.CIRCUIT_MANAGER
            )

        if self._type == "shop":
            slot = LotSubscription.objects.filter(
                    user=self._user,
                    lot_id=self.lot_pk,
                    type=LotSubscription.Type.SHOP
            )
            if slot:
                return

            LotSubscription.objects.create(
                user=self._user,
                lot_id=self.lot_pk,
                type=LotSubscription.Type.SHOP
            )

    def remove(self):
        if not self._user:
            return

        if self._type == "circuit_manager":
            lot_subscription = LotSubscription.objects.filter(
                user=self._user,
                lot_id=self.lot_pk,
                type=LotSubscription.Type.CIRCUIT_MANAGER
            )

        elif self._type == "shop":
            lot_subscription = LotSubscription.objects.filter(
                user=self._user,
                lot_id=self.lot_pk,
                type=LotSubscription.Type.SHOP
            )

        else:
            lot_subscription = None

        if lot_subscription:
            for l in lot_subscription:
                l.delete()

        return


class AddDonorForm(forms.Form):
    user = forms.CharField(label=_("Email"))

    def __init__(self, *args, **kwargs):
        self.institution = kwargs.pop("institution")
        self.lot = kwargs.pop("lot")
        self.donor = kwargs.pop("donor", None)
        super().__init__(*args, **kwargs)
        if self.donor:
            self.fields['user'].widget.attrs['readonly'] = True

    def clean(self):
        self.form_user = self.cleaned_data.get("user")
        return

    def save(self, commit=True):
        if not commit:
            return

        if self.donor:
            self.donor.email = self.form_user
            self.donor.save()
        else:
            self.donor = Donor.objects.create(
                lot=self.lot,
                email=self.form_user
            )

    def remove(self):
        if self.donor:
            self.donor.delete()

        return


class DonorAnswerForm(forms.ModelForm):
    """The donor accepts the devices received, with an optional comment,
    or reports differences with what it offered, explained in the
    comment."""

    class Meta:
        model = Donor
        fields = ['comment']
        widgets = {'comment': forms.Textarea(attrs={'rows': 3})}
        help_texts = {'comment': _(
            "Optional when you accept. To report differences, explain them: for example, "
            "devices that you offered and are missing, or devices that are not yours.")}

    def __init__(self, *args, differences=False, **kwargs):
        self.differences = differences
        super().__init__(*args, **kwargs)

    def clean_comment(self):
        comment = self.cleaned_data['comment'].strip()
        if self.differences and not comment:
            raise ValidationError(_("Explain the differences in the comment."))
        return comment


class OfferInviteForm(forms.ModelForm):
    class Meta:
        model = DonationOffer
        fields = ['email']


class DonationOfferForm(forms.ModelForm):
    """What the donor fills in on the offer web page."""

    class Meta:
        model = DonationOffer
        fields = [
            'name', 'contact_name', 'phone', 'description', 'units',
            'address', 'available_from', 'notes',
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 3}),
            'address': forms.Textarea(attrs={'rows': 2}),
            'available_from': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'notes': forms.Textarea(attrs={'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in ('name', 'description'):
            self.fields[field].required = True


class OfferAcceptForm(forms.Form):
    """The incoming lot that an accepted offer becomes."""

    name = forms.CharField(label=_("Lot name"), max_length=255)
    type = forms.ModelChoiceField(queryset=LotTag.objects.none(), label=_("Lot group"))

    def __init__(self, *args, **kwargs):
        self.offer = kwargs.pop("offer")
        super().__init__(*args, **kwargs)
        tags = LotTag.objects.filter(owner=self.offer.owner, inbox=False).order_by('order')
        self.fields['type'].queryset = tags
        self.fields['type'].initial = tags.first()
        self.fields['name'].initial = self.offer.name or self.offer.email

    def clean(self):
        cleaned_data = super().clean()
        name, type = cleaned_data.get('name'), cleaned_data.get('type')
        if name and type and Lot.objects.filter(owner=self.offer.owner, name=name, type=type).exists():
            self.add_error('name', _("There is already a lot with this name in this group."))
        return cleaned_data


class PlaceReturnDeviceForm(forms.Form):
    place = forms.CharField(
        label=_("Place to returned"),
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 3, "cols": 40})
    )


class SelectReturnDeviceForm(forms.Form):
    returned = forms.BooleanField(label="", required=False)
    device_id = forms.CharField(widget=forms.HiddenInput())
    id = forms.IntegerField(widget=forms.HiddenInput())


SelectFormSet = formset_factory(SelectReturnDeviceForm, extra=0)
