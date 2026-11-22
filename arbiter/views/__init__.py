"""All pages, one module per kind of person. Every page reaches data only through the signed-in person's own memberships."""


def register(app):
    from . import founders, judge, organizer, public, team
    for module in (public, founders, organizer, judge, team):
        module.register(app)
