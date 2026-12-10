from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from dashboard.sidebar import Entry, breadcrumb, build_sidebar, find_path
from device.models import DeviceType
from lot.models import Lot, LotTag
from user.models import Institution, User


class SidebarTests(SimpleTestCase):
    def test_path_goes_from_the_group_down_to_the_entry(self):
        entries = build_sidebar(User(is_admin=True))
        self.assertEqual(
            [e.key for e in find_path(entries, "admin.states")],
            ["admin", "admin.states"])
        self.assertEqual(
            [e.key for e in find_path(entries, "dashboard")], ["dashboard"])
        self.assertEqual(find_path(entries, "nope"), [])

    def test_admin_group_only_for_admins(self):
        entries = build_sidebar(User(is_admin=False))
        self.assertEqual(find_path(entries, "admin.states"), [])

    def test_group_links_to_its_first_entry(self):
        evidences = find_path(build_sidebar(User()), "evidences")[0]
        self.assertEqual(evidences.url, reverse("evidence:list"))

    def test_breadcrumb_is_the_path_and_then_the_tail(self):
        entry = Entry("g.e", "Entry", "admin:panel")
        path = [Entry("g", "Group", children=(entry,)), entry]
        url = reverse("admin:panel")
        self.assertEqual(breadcrumb(path), [("Group", url), ("Entry", None)])
        self.assertEqual(
            breadcrumb(path, [("Detail", None)]),
            [("Group", url), ("Entry", url), ("Detail", None)])


class SidebarViewsTests(TestCase):
    PAGES = [
        # (url name, sidebar entry, breadcrumb, title)
        ("admin:panel", "admin.panel", "Admin / Panel", "Panel"),
        ("admin:users", "admin.users", "Admin / Users", "Users"),
        ("admin:new_user", "admin.users", "Admin / Users / New user",
         "New user"),
        ("admin:states_panel", "admin.states", "Admin / States", "States"),
        ("admin:tag_panel", "admin.lot_groups", "Admin / Lot Groups",
         "Lot Groups"),
        ("admin:devicetypes_panel", "admin.product_types",
         "Admin / Product Types", "Product Types"),
        ("dashboard:overview", "dashboard", "Dashboard", "Dashboard"),
        ("dashboard:all_device", "dashboard", "Dashboard / All Products",
         "All Products"),
        ("dashboard:unassigned", "inbox", "Inbox", "Inbox"),
        ("evidence:list", "evidences.list", "Evidences / List of evidences",
         "List of evidences"),
        ("evidence:json", "evidences.json", "Evidences / Upload JSON file",
         "Upload JSON file"),
        ("evidence:spreadsheet", "evidences.spreadsheet",
         "Evidences / Upload Spreadsheet", "Upload Spreadsheet"),
        ("evidence:photo", "evidences.photo", "Evidences / Upload Photo",
         "Upload Photo"),
        ("evidence:form", "evidences.form", "Evidences / Fill in form",
         "Fill in form"),
        # Outside the sidebar: the view gives all of its crumbs.
        ("user:panel", "", "User / Panel", "User"),
    ]

    def setUp(self):
        self.institution = Institution.objects.create(name="Inst")
        self.admin = User.objects.create(
            email="admin@test.local", institution=self.institution,
            is_admin=True)
        LotTag.objects.create(
            name="Inbox", owner=self.institution, inbox=True, order=0)
        self.tag = LotTag.objects.create(
            name="Entrada", owner=self.institution, order=1)
        self.client.force_login(self.admin)

    def assertPage(self, url, entry, crumbs, title=None):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        context = response.context
        self.assertEqual(context["sidebar_entry"], entry)
        self.assertEqual(
            " / ".join(str(label) for label, _ in context["breadcrumb"]),
            crumbs)
        if title is not None:
            self.assertEqual(str(context["title"]), title)
        return response

    def test_pages(self):
        for name, entry, crumbs, title in self.PAGES:
            with self.subTest(name):
                self.assertPage(reverse(name), entry, crumbs, title)

    def test_lot_pages_go_through_their_lot_group(self):
        lot = Lot.objects.create(
            name="Donation 1", owner=self.institution, type=self.tag)
        group = f"lots.{self.tag.id}"
        self.assertPage(
            reverse("lot:tags", args=[self.tag.id]), group, "Lots / Entrada",
            # A lot group is not a lot: its title says so.
            "Lot Group - Entrada")
        self.assertPage(
            reverse("dashboard:lot", args=[lot.id]), group,
            "Lots / Entrada / Donation 1")
        self.assertPage(
            reverse("lot:add_property", args=[lot.id]), group,
            "Lots / Entrada / Donation 1 / Properties / New property")
        response = self.assertPage(
            reverse("lot:delete") + f"?select={lot.id}", "lots",
            "Lots / Delete")
        self.assertContains(response, "Donation 1")

    def test_product_type_attributes_go_through_the_product_type(self):
        device_type = DeviceType.objects.create(
            name="Tablet", institution=self.institution)
        self.assertPage(
            reverse("admin:attributes_panel", args=[device_type.pk]),
            "admin.product_types",
            f"Admin / Product Types / {device_type.display_name}")

    def test_inbox_takes_the_name_of_the_inbox_lot_group(self):
        LotTag.objects.filter(inbox=True).update(name="Entrada pendiente")
        self.assertPage(
            reverse("dashboard:unassigned"), "inbox", "Entrada pendiente",
            "Entrada pendiente")

    def test_sidebar_marks_the_entry_and_expands_its_group(self):
        response = self.client.get(reverse("evidence:json"))
        self.assertContains(
            response, 'class="nav-link active2" href="/evidence/json"')
        self.assertContains(
            response, 'accordion-collapse expanded" id="ul_evidences"')
        self.assertContains(
            response, 'accordion-collapse collapse" id="ul_admin"')
        # No separator after the last crumb.
        self.assertNotRegex(
            response.content.decode(), r"Upload JSON file\s*/\s*</i>")

    def test_former_addresses_redirect_to_the_new_ones(self):
        for old, new in [
            ("/evidence/upload", "/evidence/json"),
            ("/evidence/import", "/evidence/spreadsheet"),
            ("/product/add/", "/evidence/form"),
        ]:
            with self.subTest(old):
                self.assertRedirects(
                    self.client.get(old + "?a=1"), new + "?a=1",
                    status_code=301, fetch_redirect_response=False)
