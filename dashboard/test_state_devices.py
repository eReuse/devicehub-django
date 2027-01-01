import re
import uuid

from django.test import TestCase
from django.urls import reverse

from action.models import State, StateDefinition
from evidence.models import RootAlias, SystemProperty
from user.models import Institution, User


A, B, C = "ereuse24:aaaaaa", "ereuse24:bbbbbb", "ereuse24:cccccc"


class StateDevicesTests(TestCase):
    """The States group of the sidebar and the page of each state."""

    def setUp(self):
        self.institution = Institution.objects.create(name="Inst")
        self.user = User.objects.create(
            email="u@test.local", institution=self.institution)
        self.received, self.repaired, self.recycled = [
            StateDefinition.objects.create(
                institution=self.institution, state=state)
            for state in ("Received", "Repaired", "Recycled")]
        for device in (A, B, C):
            self.create_device(device, self.institution)
        self.client.force_login(self.user)

    def create_device(self, device, institution):
        # A new product starts in the first state of its institution.
        SystemProperty.objects.create(
            owner=institution, uuid=uuid.uuid4(), value=device)

    def change(self, device, state):
        State.change(self.institution, device, state)

    def page(self, state):
        return self.client.get(reverse("dashboard:state", args=[state.pk]))

    def states_group(self, response):
        html = response.content.decode()
        return html.split('id="ul_states"')[1].split("</ul>")[0]

    def menu(self, response):
        """[(state, products)] as shown in the States group."""
        return [
            (state, int(count)) for state, count in re.findall(
                r'href="/dashboard/state/\d+/">\s*(\w+)\s*<span[^>]*>(\d+)<',
                self.states_group(response))]

    def test_menu_lists_the_states_with_products_in_order(self):
        self.change(A, self.repaired)
        other = Institution.objects.create(name="Other")
        self.create_device("ereuse24:dddddd", other)
        response = self.client.get(reverse("dashboard:all_device"))
        self.assertEqual(self.menu(response), [("Received", 2), ("Repaired", 1)])
        self.repaired.order, self.received.order = 1, 2
        self.repaired.save()
        self.received.save()
        response = self.client.get(reverse("dashboard:all_device"))
        self.assertEqual(self.menu(response), [("Repaired", 1), ("Received", 2)])

    def test_page_lists_the_products_in_the_state(self):
        self.change(A, self.repaired)
        response = self.page(self.repaired)
        self.assertEqual(
            [row["id"] for row in response.context["table"].data], [A])
        self.assertEqual(response.context["title"], "State - Repaired")
        self.assertEqual(
            [str(label) for label, _ in response.context["breadcrumb"]],
            ["States", "Repaired"])
        self.assertContains(
            response, 'accordion-collapse expanded" id="ul_states"')
        self.assertContains(
            response, 'class="nav-link pe-0 active2" href="%s"' % reverse(
                "dashboard:state", args=[self.repaired.pk]))

    def test_product_merged_into_another_is_not_counted(self):
        # Its state is kept in case they are split again, but no page shows it.
        self.change(B, self.repaired)
        RootAlias.set_alias(self.institution, A, B, user=self.user)
        response = self.page(self.repaired)
        self.assertEqual(self.menu(response), [("Received", 1), ("Repaired", 1)])
        self.assertEqual(response.context["count"], 1)

    def test_menu_follows_a_bulk_state_change(self):
        page = reverse("dashboard:state", args=[self.received.pk])
        response = self.client.post(
            reverse("action:bulk_change_state", args=[self.repaired.pk]),
            {"devices": [A, B, C]}, HTTP_REFERER=page, follow=True)
        # The state left without products stays while its page is shown.
        self.assertEqual(response.redirect_chain[-1][0], page)
        self.assertEqual(self.menu(response), [("Received", 0), ("Repaired", 3)])
        response = self.client.get(reverse("dashboard:all_device"))
        self.assertEqual(self.menu(response), [("Repaired", 3)])

    def test_state_of_another_institution_is_not_found(self):
        other = Institution.objects.create(name="Other")
        state = StateDefinition.objects.create(
            institution=other, state="Repaired")
        self.assertEqual(self.page(state).status_code, 404)

    def test_menu_without_products(self):
        other = Institution.objects.create(name="Other")
        self.client.force_login(User.objects.create(
            email="o@test.local", institution=other))
        response = self.client.get(reverse("dashboard:all_device"))
        self.assertIn("No products", self.states_group(response))
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:all_device"))
        self.assertNotIn("No products", self.states_group(response))
