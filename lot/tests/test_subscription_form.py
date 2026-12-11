from django.test import TestCase
from django.utils import translation

from lot.forms import LotSubscriptionForm
from lot.models import Lot, LotTag, LotSubscription
from user.models import Institution, User


class LotSubscriptionFormTests(TestCase):

    def setUp(self):
        self.institution = Institution.objects.create(name="Test Institution")
        self.user = User.objects.create(
            email="shop@test.local",
            institution=self.institution,
        )
        tag = LotTag.objects.create(name="default", owner=self.institution)
        self.lot = Lot.objects.create(
            name="lot-a", owner=self.institution, type=tag)
        LotSubscription.objects.create(
            lot=self.lot, user=self.user, type=LotSubscription.Type.SHOP)

    def subscribe_again(self):
        form = LotSubscriptionForm(
            data={"user": "shop@test.local", "type": "shop"},
            institution=self.institution,
            lot_pk=self.lot.pk,
        )
        self.assertFalse(form.is_valid())
        return list(form.non_field_errors())

    def test_already_subscribed_with_the_same_type(self):
        self.assertEqual(
            self.subscribe_again(),
            ["shop@test.local is already subscribed as Shop"])
        with translation.override("es"):
            self.assertEqual(
                self.subscribe_again(),
                ["shop@test.local ya está suscrito como Tienda"])
