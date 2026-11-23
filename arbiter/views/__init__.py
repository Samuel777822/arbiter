"""All pages, one module per kind of person. Every page reaches data only through the signed-in person's own memberships."""


def register(app):
    from . import founders, gallery, judge, org_event, organizer, progress_view, public, team
    for module in (public, founders, organizer, org_event, judge, team, gallery, progress_view):
        module.register(app)
