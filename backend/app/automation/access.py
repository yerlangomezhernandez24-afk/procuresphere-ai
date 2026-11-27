from ..enterprise.core import Actor, fail, one


def active_actor(db, org, user, correlation, *, delegated=False):
    profile = one(db, """
        SELECT m.roles,m.department_id FROM memberships m JOIN users u ON u.id=m.user_id
        WHERE m.org_id=:org AND m.user_id=:user AND m.active AND u.active
        FOR SHARE OF m
    """, org=org, user=user)
    if not profile:
        fail(403, "inactive_workflow_actor", "La membresía del actor ya no está vigente.")
    roles = tuple(profile["roles"])
    if delegated:
        roles = tuple(role for role in roles if role == "payables_analyst")
    actor = Actor(user, org, roles, profile["department_id"], correlation)
    if delegated:
        actor.require("automation.start")
    return actor
