"""The left sidebar, as data.

Each view says which entry of the sidebar it belongs to (``sidebar_entry``)
and the rest follows from here: the entry marked as active and the first
levels of the breadcrumb. The app URLs do not follow a
single scheme (the Inbox is /dashboard/, the Dashboard is /dashboard/overview,
a lot group is /lot/group/<id>/ but a lot is /dashboard/<id>/...), so none of
this is derived from them.

Keys are dotted: ``"<group>.<entry>"`` for an entry inside a group and
``"<entry>"`` for a top level one. The lot groups are entries built from the
institution's LotTags, with key ``"lots.<tag id>"``, and the states those
built from its StateDefinitions, with key ``"states.<definition id>"``.
"""
from dataclasses import dataclass

from django.urls import reverse
from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True)
class Entry:
    key: str
    label: str
    url_name: str = ""
    url_args: tuple = ()
    icon: str = ""
    children: tuple = ()
    # Products shown next to the label. An entry with none is only shown while
    # it is the active one.
    count: int | None = None

    @property
    def url(self):
        if self.url_name:
            return reverse(self.url_name, args=self.url_args)
        # A group has no page of its own: its crumb links to its first entry.
        return self.children[0].url if self.children else ""


ADMIN = Entry("admin", _("Admin"), icon="bi-person-fill-gear", children=(
    Entry("admin.panel", _("Panel"), "admin:panel"),
    Entry("admin.users", _("Users"), "admin:users"),
    Entry("admin.states", _("States"), "admin:states_panel"),
    Entry("admin.lot_groups", _("Lot Groups"), "admin:tag_panel"),
    Entry("admin.product_types", _("Product Types"), "admin:devicetypes_panel"),
))

DASHBOARD = Entry(
    "dashboard", _("Dashboard"), "dashboard:overview", icon="bi-columns-gap")

EVIDENCES = Entry("evidences", _("Evidences"), icon="bi-card-list", children=(
    Entry("evidences.list", _("List of evidences"), "evidence:list"),
    Entry("evidences.json", _("Upload JSON file"), "evidence:json"),
    Entry("evidences.spreadsheet", _("Upload Spreadsheet"),
          "evidence:spreadsheet"),
    Entry("evidences.photo", _("Upload Photo"), "evidence:photo"),
    Entry("evidences.form", _("Fill in form"), "evidence:form"),
))


def lot_group_key(tag_id):
    return f"lots.{tag_id}"


def state_key(definition_id):
    return f"states.{definition_id}"


def build_sidebar(user, lot_tags=(), states=()):
    """The entries of the sidebar for ``user``, in order.

    ``lot_tags`` are the institution's LotTags in sidebar order: the one
    marked as inbox becomes the Inbox entry and the others the entries of
    the Lots group. ``states`` are its StateDefinitions in order, as
    (definition, number of products) pairs.
    """
    entries = []
    if getattr(user, "is_admin", False):
        entries.append(ADMIN)
    entries.append(DASHBOARD)
    for tag in lot_tags:
        if tag.inbox:
            entries.append(Entry(
                "inbox", tag.name, "dashboard:unassigned", icon="bi-inbox"))
    entries.append(Entry("lots", _("Lots"), icon="bi-database", children=tuple(
        Entry(lot_group_key(tag.id), tag.name, "lot:tags", url_args=(tag.id,))
        for tag in lot_tags if not tag.inbox
    )))
    entries.append(Entry(
        "states", _("States"), icon="bi-tags",
        count=sum(count for _definition, count in states),
        children=tuple(
            Entry(state_key(definition.id), definition.state, "dashboard:state",
                  url_args=(definition.id,), count=count)
            for definition, count in states
        )))
    entries.append(EVIDENCES)
    return entries


def find_path(entries, key):
    """The entries from the top of the sidebar down to ``key``, or []."""
    for entry in entries:
        if entry.key == key:
            return [entry]
        for child in entry.children:
            if child.key == key:
                return [entry, child]
    return []


def breadcrumb(path, tail=()):
    """The sidebar path followed by the view's own crumbs.

    Every crumb links to its page except the last one, the page being shown.
    """
    crumbs = [(entry.label, entry.url) for entry in path] + list(tail or ())
    if crumbs:
        crumbs[-1] = (crumbs[-1][0], None)
    return crumbs
