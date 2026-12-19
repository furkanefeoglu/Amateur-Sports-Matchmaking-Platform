"""Nurhan Aliyev — unread indicators and the venue/message page styles.

The application discovers this blueprint automatically. The original routes still
control access, pagination, sending and moderation. No existing endpoint is replaced.
"""
from flask import (
    Blueprint, abort, current_app, g, redirect, request, template_rendered, url_for,
)
from itsdangerous import BadData, URLSafeTimedSerializer
from psycopg import errors
from markupsafe import Markup

from ..auth import login_required
from ..db import execute, get_db, load_query, query

bp = Blueprint("message_reads", __name__)
PAGE_SIZE = 20
STATUS = load_query("message_read_status.sql")
# A deployment, deletion or permission change can occur after a page was rendered.
TRACKING_ERRORS = (
    errors.ReadOnlySqlTransaction, errors.UndefinedTable, errors.UndefinedColumn,
    errors.InsufficientPrivilege, errors.InvalidColumnReference, errors.ForeignKeyViolation,
    errors.LockNotAvailable, errors.DeadlockDetected, errors.SerializationFailure,
)
STYLES = {"venues": "venues.css", "messages": "messages.css"}

# Every statement uses the same visibility rules, including the POST. The SQL
# prefix comes from a fixed file. Values from the request use psycopg parameters.
VISIBLE = "WITH visible AS (\n" + load_query("message_threads.sql") + "\n) "
UNREAD = """
    incoming AND NOT EXISTS (
        SELECT 1 FROM message_reads r
        WHERE r.user_id = %(uid)s AND r.message_id = v.message_id
    )
"""

# Number all visible rows before filtering. An unread message behind 20 newer
# replies must link to page two, even if all those replies have already been read.
INBOX = VISIBLE + """, numbered AS (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY kind, target ORDER BY sent_at DESC, message_id DESC
    ) AS position
    FROM visible
)
SELECT kind, target, title, COUNT(*) AS unread, MAX(sent_at) AS latest,
       1 + (MIN(position) - 1) / %(size)s AS first_page,
       SUM(COUNT(*)) OVER () AS total
FROM numbered v
WHERE """ + UNREAD + """
GROUP BY kind, target, title
ORDER BY latest DESC, kind, target
LIMIT %(limit)s OFFSET %(offset)s
"""

PAGE_UNREAD = VISIBLE + """
    SELECT message_id FROM visible v WHERE v.message_id = ANY(%(ids)s)
    AND """ + UNREAD

MARK_READ = VISIBLE + """
    INSERT INTO message_reads (user_id, message_id)
    SELECT %(uid)s, message_id FROM visible v
    WHERE incoming AND v.message_id = ANY(%(ids)s)
    ON CONFLICT (user_id, message_id) DO NOTHING
"""


def _signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="message-reads-v1")


def _remember_page(sender, template, context, **extra):
    # Use the exact rows the existing authorized view rendered. Re-running its
    # OFFSET query could pick up messages that arrived after the page was built.
    if template.name == "messages/conversation.html" and request.endpoint == "messages.conversation":
        g.displayed_messages = [row["message_id"] for row in context["rows"]]


@bp.record_once
def _register(state):
    template_rendered.connect(_remember_page, sender=state.app)


def _inbox(uid):
    page = min(100000, max(1, request.args.get("unread_page", 1, type=int)))
    params = {"uid": uid, "size": PAGE_SIZE, "limit": PAGE_SIZE + 1, "offset": (page - 1) * PAGE_SIZE}
    threads = query(INBOX, params)
    if not threads and page > 1:
        # The last unread thread may just have disappeared.
        page = 1
        threads = query(INBOX, {**params, "offset": 0})
    return dict(threads=threads[:PAGE_SIZE], total=int(threads[0]["total"]) if threads else 0,
                more=len(threads) > PAGE_SIZE, page=page)


def _conversation(uid):
    ids = g.get("displayed_messages", [])
    if not ids:
        return {}
    unread = {row["message_id"] for row in query(PAGE_UNREAD, {"uid": uid, "ids": ids})}
    if not unread:
        return {}
    # A browser can acknowledge only this user's incoming messages on this page.
    page = min(100000, max(1, request.args.get("page", 1, type=int)))
    token = _signer().dumps([uid, sorted(unread), request.view_args["kind"],
                             request.view_args["target"], page])
    return dict(token=token, positions=[i for i, mid in enumerate(ids) if mid in unread])


@bp.post("/messages/read")
@login_required
def mark_read():
    token = request.form.get("receipt", "")
    if not token or len(token) > 2048:
        abort(400)
    try:
        uid, ids, kind, target, page = _signer().loads(token, max_age=3600)
    except (BadData, TypeError, ValueError):
        abort(403)
    if uid != g.user["user_id"]:
        abort(403)
    if (not isinstance(ids, list) or not 1 <= len(ids) <= PAGE_SIZE
            or any(type(mid) is not int or not 1 <= mid <= 2147483647 for mid in ids)):
        abort(400)
    status = query(STATUS, one=True)
    if not status["compatible"] or not status["readable"]:
        abort(409, description="Read tracking is unavailable. Refresh the conversation.")
    if not status["writable"]:
        abort(403)
    if kind not in ("team", "match", "direct", "archived"):
        abort(400)
    # A hidden post, a deleted post or a board the reader left is now excluded.
    try:
        execute("SET LOCAL lock_timeout = '3s'")
        execute(MARK_READ, {"uid": uid, "ids": ids})
        get_db().commit()
    except TRACKING_ERRORS:
        get_db().rollback()
        abort(409, description="Read status was not saved. Reload the conversation.")
    if request.accept_mimetypes.best == "application/json":
        return {"ok": True}
    return redirect(url_for("messages.conversation", kind=kind, target=target, page=page), 303)


@bp.after_app_request
def add_page_extras(response):
    # base.html has no stylesheet or page-extension block. Add only the new
    # tags to successful HTML responses of the two named blueprints.
    if (request.blueprint not in STYLES or response.status_code != 200
            or response.mimetype != "text/html" or response.is_streamed or request.method == "HEAD"):
        return response
    html = response.get_data(as_text=True)
    css = url_for("static", filename=STYLES[request.blueprint])
    link = Markup('<link rel="stylesheet" href="{}">\n').format(css)
    html = html.replace("</head>", str(link) + "</head>", 1)
    if request.blueprint == "messages" and g.user and request.method == "GET":
        uid = g.user["user_id"]
        data = {}
        try:
            status = query(STATUS, one=True)
            if status["compatible"] and status["readable"]:
                if request.endpoint == "messages.index":
                    data = _inbox(uid)
                elif request.endpoint == "messages.conversation" and status["writable"]:
                    data = _conversation(uid)
                if not status["writable"]:
                    data["read_only"] = True
            elif g.user["role"] == "admin" and request.endpoint == "messages.index":
                data = {"setup_needed": True}
        except TRACKING_ERRORS:
            # The original page can still be displayed if receipt tracking failed.
            get_db().rollback()
            data = {"tracking_unavailable": True}
        if data:
            panel = current_app.jinja_env.get_template("messages/unread.html").render(**data)
            html = html.replace("</h1>", "</h1>" + panel, 1)
        response.cache_control.no_store = True
    response.set_data(html)
    return response