import re
from unittest import mock

from admin.views import PanelView
from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from dashboard.help import help_url
from lot.models import Lot, LotTag
from user.models import Institution, User

BASE = settings.HELP_BASE_URL


class HelpUrlTests(SimpleTestCase):
    def test_english_is_the_root_of_the_help_site(self):
        self.assertEqual(
            help_url("admin/#states", language="en"), BASE + "admin/#states")

    def test_spanish_and_catalan_have_their_own_prefix(self):
        self.assertEqual(
            help_url("admin/#states", language="es"),
            BASE + "es/admin/#states")
        self.assertEqual(
            help_url("admin/#states", language="ca"),
            BASE + "ca/admin/#states")

    def test_regional_variants_use_the_base_language(self):
        self.assertEqual(
            help_url("lot/", language="es-ES"), BASE + "es/lot/")
        self.assertEqual(
            help_url("lot/", language="en-us"), BASE + "lot/")

    def test_unknown_language_falls_back_to_english(self):
        self.assertEqual(help_url("lot/", language="fr"), BASE + "lot/")

    def test_empty_page_is_the_help_home_with_trailing_slash(self):
        self.assertEqual(help_url("", language="en"), BASE)
        self.assertEqual(help_url("", language="ca"), BASE + "ca/")

    def test_leading_slash_in_page_is_ignored(self):
        self.assertEqual(help_url("/lot/", language="en"), BASE + "lot/")

    @override_settings(HELP_BASE_URL="https://help.example.org/docs")
    def test_base_url_comes_from_settings(self):
        self.assertEqual(
            help_url("lot/", language="es"),
            "https://help.example.org/docs/es/lot/")

    def test_uses_the_active_language_by_default(self):
        with translation.override("ca"):
            self.assertEqual(help_url("lot/"), BASE + "ca/lot/")
        with translation.override("en"):
            self.assertEqual(help_url("lot/"), BASE + "lot/")


class ContextualHelpLinkTests(TestCase):
    """The icon next to the title links to the help of the view; the Help
    entry of the user menu follows it and falls back to the help home."""

    ICON = "fas fa-question-circle text-secondary h6 align-top"
    # The element that wraps the help icon next to the title.
    ICON_WRAPPER = re.compile(
        r'<(a|span) ([^>]*)>\s*<i class="' + re.escape(ICON) + '"')

    def setUp(self):
        self.institution = Institution.objects.create(name="Inst")
        self.admin = User.objects.create(
            email="admin@test.local", institution=self.institution,
            is_admin=True)
        self.client.force_login(self.admin)

    def _get(self, name, lang="en", **params):
        return self.client.get(
            reverse(name), params, HTTP_ACCEPT_LANGUAGE=lang)

    def _icon_wrapper(self, html):
        match = self.ICON_WRAPPER.search(html)
        self.assertIsNotNone(match, "help icon not found next to the title")
        return match.group(1), match.group(2)

    def test_states_panel_icon_is_a_link_to_the_states_help(self):
        html = self._get("admin:states_panel").content.decode()
        tag, attrs = self._icon_wrapper(html)
        self.assertEqual(tag, "a")
        self.assertIn(f'href="{BASE}admin/#states"', attrs)
        self.assertIn('target="_blank"', attrs)
        self.assertIn('rel="noopener noreferrer"', attrs)

    def test_view_with_help_text_and_no_help_page_keeps_a_plain_tooltip(self):
        html = self._get("admin:add_state_definition").content.decode()
        tag, attrs = self._icon_wrapper(html)
        self.assertEqual(tag, "span")
        self.assertIn(
            "State definitions are the custom finite states", attrs)
        self.assertNotIn("href=", attrs)

    def test_states_panel_keeps_its_help_text_in_the_tooltip(self):
        html = self._get("admin:states_panel").content.decode()
        self.assertIn("State definitions are the custom finite states", html)

    def test_link_follows_the_user_language(self):
        html = self._get("admin:states_panel", lang="es").content.decode()
        self.assertIn(f'href="{BASE}es/admin/#states"', html)
        self.assertIn('aria-label="Ayuda:', html)

        html = self._get("admin:states_panel", lang="ca").content.decode()
        self.assertIn(f'href="{BASE}ca/admin/#states"', html)

    def test_user_menu_help_points_to_the_view_help(self):
        html = self._get("admin:states_panel").content.decode()
        menu = f'class="dropdown-item" href="{BASE}admin/#states"'
        self.assertIn(menu, html)

    @mock.patch.object(PanelView, "help_page", "")
    def test_view_without_help_page_has_no_icon_and_menu_goes_to_home(self):
        html = self._get("admin:panel").content.decode()
        self.assertNotIn(self.ICON, html)
        self.assertIn(f'class="dropdown-item" href="{BASE}"', html)

    def test_delete_lots_page_keeps_the_general_context(self):
        tag = LotTag.objects.create(name="t", owner=self.institution)
        lot = Lot.objects.create(
            name="Old donations", owner=self.institution, type=tag)
        response = self._get("lot:delete", select=[lot.id])
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn(
            f'class="dropdown-item" href="{BASE}lot/#delete-lots"', html)
        self.assertIn("Old donations", html)

    @mock.patch.object(PanelView, "help_page", "")
    def test_menu_help_home_follows_the_user_language(self):
        html = self._get("admin:panel", lang="ca").content.decode()
        self.assertIn(f'class="dropdown-item" href="{BASE}ca/"', html)
