"""Moderator rules: read for moderators, edit for global admins, with history.

``/admin/moderaattoriohjeet/`` lists the rules. Each rule has a version history
(who changed what and why) and a comparison between any two versions. Cases link
to a rule from their notes and reject/close reasons
(see ``utils/moderation_rules.py``).
"""
import hmac

from flask import Blueprint, abort, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

from mielenosoitukset_fi.utils import moderation_rules as rules
from mielenosoitukset_fi.utils.flashing import flash_message
from mielenosoitukset_fi.utils.wrappers import admin_required, global_permission_required

from .board_compliance import governance_csrf_token
from .utils import mongo

admin_moderation_rules_bp = Blueprint(
    "admin_moderation_rules",
    __name__,
    url_prefix="/admin/moderaattoriohjeet",
)


def _can_edit():
    return bool(getattr(current_user, "global_admin", False))


def _check_csrf():
    expected = session.get("governance_csrf_token", "")
    given = request.form.get("csrf_token", "")
    if not expected or not hmac.compare_digest(expected.encode(), given.encode()):
        abort(403)


def _rule_or_404(slug):
    rule = rules.get_rule(mongo, slug)
    if not rule:
        abort(404)
    return rule


@admin_moderation_rules_bp.route("/")
@login_required
@admin_required
@global_permission_required("LIST_CASES")
def index():
    return render_template(
        "admin_V2/moderation_rules/index.html",
        rules=rules.list_rules(mongo),
        can_edit=_can_edit(),
    )


@admin_moderation_rules_bp.route("/uusi", methods=["GET", "POST"])
@login_required
@admin_required
def new():
    if not _can_edit():
        abort(403)
    form = {"slug": "", "title": "", "body": "", "note": ""}
    error = None
    if request.method == "POST":
        _check_csrf()
        form = {k: request.form.get(k, "") for k in form}
        try:
            rules.create_rule(mongo, form["slug"], form["title"], form["body"], form["note"], current_user.username)
        except rules.RuleError as exc:
            error = str(exc)
        else:
            flash_message("Sääntö lisätty.", "success")
            return redirect(url_for("admin_moderation_rules.view", slug=form["slug"].strip().lower()), code=303)
    return render_template(
        "admin_V2/moderation_rules/edit.html",
        rule=None, form=form, error=error, csrf_token_value=governance_csrf_token(),
    ), (400 if error else 200)


@admin_moderation_rules_bp.route("/<slug>/")
@login_required
@admin_required
@global_permission_required("LIST_CASES")
def view(slug):
    rule = _rule_or_404(slug)
    return render_template(
        "admin_V2/moderation_rules/view.html",
        rule=rule,
        version=None,
        can_edit=_can_edit(),
        case_count=rules.count_case_links(mongo, slug),
    )


@admin_moderation_rules_bp.route("/<slug>/v/<int:number>")
@login_required
@admin_required
@global_permission_required("LIST_CASES")
def view_version(slug, number):
    rule = _rule_or_404(slug)
    if number > rules.MAX_VERSION:
        abort(404)
    old = rules.get_version(mongo, slug, number)
    if not old:
        abort(404)
    return render_template(
        "admin_V2/moderation_rules/view.html",
        rule=rule, version=old, can_edit=_can_edit(), case_count=rules.count_case_links(mongo, slug),
    )


@admin_moderation_rules_bp.route("/<slug>/historia")
@login_required
@admin_required
@global_permission_required("LIST_CASES")
def history(slug):
    rule = _rule_or_404(slug)
    rows = rules.versions(mongo, slug)
    diff = None
    try:
        a = int(request.args.get("a", ""))
        b = int(request.args.get("b", ""))
    except ValueError:
        a = b = None
    if a and b and max(a, b) > rules.MAX_VERSION:
        abort(404)
    if a and b:
        old, new_ = rules.get_version(mongo, slug, a), rules.get_version(mongo, slug, b)
        if not old or not new_:
            abort(404)
        diff = {
            "a": a, "b": b,
            "title_changed": old["title"] != new_["title"],
            "old_title": old["title"], "new_title": new_["title"],
            "lines": rules.diff_lines(old["body"], new_["body"]),
        }
    elif len(rows) >= 2:
        # Default comparison: the latest change.
        return redirect(
            url_for("admin_moderation_rules.history", slug=slug, a=rows[1]["version"], b=rows[0]["version"]),
            code=302,
        )
    return render_template(
        "admin_V2/moderation_rules/history.html", rule=rule, versions=rows, diff=diff, can_edit=_can_edit(),
    )


@admin_moderation_rules_bp.route("/<slug>/muokkaa", methods=["GET", "POST"])
@login_required
@admin_required
def edit(slug):
    if not _can_edit():
        abort(403)
    rule = _rule_or_404(slug)
    form = {"title": rule["title"], "body": rule["body"], "note": "", "version": str(rule["version"])}
    error = None
    if request.method == "POST":
        _check_csrf()
        form = {k: request.form.get(k, "") for k in form}
        try:
            rules.update_rule(
                mongo, slug, form["title"], form["body"], form["note"],
                current_user.username, form["version"],
            )
        except (rules.RuleError, ValueError) as exc:
            error = str(exc) if isinstance(exc, rules.RuleError) else "Virheellinen versio."
        else:
            flash_message("Uusi versio tallennettu.", "success")
            return redirect(url_for("admin_moderation_rules.view", slug=slug), code=303)
    return render_template(
        "admin_V2/moderation_rules/edit.html",
        rule=rule, form=form, error=error, csrf_token_value=governance_csrf_token(),
    ), (400 if error else 200)
