"""Error pages (owner: Baturalp Taha Yılmaz; NFR-05: clear error messages).

Every HTTP error is shown inside the normal layout, so the menu stays available. The status code is kept.
"""
from flask import Blueprint, render_template
from werkzeug.exceptions import HTTPException, InternalServerError

bp = Blueprint("errors", __name__)
TEXT = {
    400: ("Invalid request", "The address or the form contains an invalid value. Go back and try again."),
    403: ("No permission", "You are logged in, but this page or action belongs to another user or role."),
    404: ("Page not found", "The page does not exist, or the record has been deleted."),
    405: ("Action not allowed", "This address only works from a button or form in the application."),
    500: ("Something went wrong", "Your last action was not saved. Please try again."),
}


@bp.app_errorhandler(HTTPException)
def http_error(error):
    if error.code is None or error.code < 400:  # redirects raised by the router
        return error
    title, text = TEXT.get(error.code, (error.name, error.description))
    if error.description != type(error).description:  # the route gave its own reason: abort(403, description=...)
        text = error.description
    return render_template("error.html", code=error.code, title=title, text=text), error.code


@bp.app_errorhandler(InternalServerError)
def server_error(error):
    """Unexpected exception: db.close_db rolls the transaction back, so no half-finished change is stored."""
    title, text = TEXT[500]
    return render_template("error.html", code=500, title=title, text=text), 500
