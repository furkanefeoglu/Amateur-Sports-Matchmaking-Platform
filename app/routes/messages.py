"""Match/team boards and direct messaging (Nurhan Aliyev, FR-17/18)."""
import psycopg
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from ..auth import login_required
from ..db import execute, get_db, query

bp = Blueprint('messages', __name__, url_prefix='/messages')
NAV = [{'label':'Messages','endpoint':'messages.index','show':'user','order':50}]

@bp.route('/')
@login_required
def index():
    uid = g.user['user_id']
    pages = {key: max(1, min(request.args.get(key, 1, type=int), 100000))
             for key in ('teams_page','matches_page','contacts_page','archived_page','inactive_page')}
    teams = query('SELECT t.team_id,t.name FROM teams t JOIN team_members tm USING(team_id) WHERE tm.user_id=%s ORDER BY t.name,t.team_id LIMIT 21 OFFSET %s', (uid,(pages['teams_page']-1)*20))
    matches = query('SELECT m.match_id,m.title,m.start_time FROM matches m JOIN match_participants mp USING(match_id) WHERE mp.user_id=%s ORDER BY m.start_time DESC,m.match_id DESC LIMIT 21 OFFSET %s', (uid,(pages['matches_page']-1)*20))
    contacts = query('''SELECT u.user_id,u.username FROM users u WHERE u.user_id<>%s AND u.is_active AND
        (EXISTS (SELECT 1 FROM teams t WHERE t.captain_id=u.user_id) OR
         EXISTS (SELECT 1 FROM matches m WHERE m.organizer_id=u.user_id) OR
         EXISTS (SELECT 1 FROM messages x WHERE NOT x.is_hidden AND
         ((x.sender_id=%s AND x.recipient_id=u.user_id) OR (x.recipient_id=%s AND x.sender_id=u.user_id)))) ORDER BY u.username,u.user_id LIMIT 21 OFFSET %s''', (uid,uid,uid,(pages['contacts_page']-1)*20))
    archived = query('''SELECT original_recipient_id AS peer_id FROM messages
        WHERE sender_id=%s AND recipient_id IS NULL AND original_recipient_id IS NOT NULL AND NOT is_hidden
        UNION SELECT original_sender_id FROM messages
        WHERE recipient_id=%s AND sender_id IS NULL AND NOT is_hidden ORDER BY peer_id LIMIT 21 OFFSET %s''', (uid,uid,(pages['archived_page']-1)*20))
    inactive = query('''SELECT DISTINCT u.user_id, u.username FROM users u JOIN messages x ON
        ((x.sender_id=%s AND x.recipient_id=u.user_id) OR (x.recipient_id=%s AND x.sender_id=u.user_id))
        WHERE NOT u.is_active AND NOT x.is_hidden ORDER BY u.username,u.user_id LIMIT 21 OFFSET %s''', (uid,uid,(pages['inactive_page']-1)*20))
    pagers = {}
    for key, rows in zip(pages, (teams,matches,contacts,archived,inactive)):
        page = pages[key]
        pagers[key] = {'page': page,
            'prev': url_for('messages.index', **dict(pages, **{key: page-1})) if page>1 else None,
            'next': url_for('messages.index', **dict(pages, **{key: page+1})) if len(rows)>20 and page<100000 else None}
    return render_template('messages/messages.html', teams=teams[:20],matches=matches[:20],contacts=contacts[:20],
                           archived=archived[:20],inactive=inactive[:20],pagers=pagers)

@bp.get('/direct')
@login_required
def open_direct():
    target = request.args.get('target', type=int)
    if target is None or target < 1:
        abort(400)
    if target > 2147483647:
        abort(404)
    return redirect(url_for('messages.conversation', kind='direct', target=target))

@bp.route('/<kind>/<int:target>', methods=['GET','POST'])
@login_required
def conversation(kind,target):
    uid = g.user['user_id']
    if not 1 <= target <= 2147483647:
        abort(404)
    can_send = True
    if kind == 'team':
        row = query('SELECT t.name AS title FROM teams t JOIN team_members tm USING(team_id) WHERE t.team_id=%s AND tm.user_id=%s', (target,uid), one=True)
        if row is None and not query('SELECT 1 FROM teams WHERE team_id=%s', (target,), one=True):
            abort(404)
        read_sql = 'x.team_id=%s'
        read_params = (target,)
    elif kind == 'match':
        row = query('SELECT m.title,m.start_time FROM matches m JOIN match_participants mp USING(match_id) WHERE m.match_id=%s AND mp.user_id=%s', (target,uid), one=True)
        if row is None and not query('SELECT 1 FROM matches WHERE match_id=%s', (target,), one=True):
            abort(404)
        read_sql = 'x.match_id=%s'
        read_params = (target,)
    elif kind == 'direct':
        if target == uid:
            abort(403)
        row = query('SELECT username AS title, is_active FROM users WHERE user_id=%s', (target,), one=True)
        if row is None:
            abort(404)
        read_sql = '((x.sender_id=%s AND x.recipient_id=%s) OR (x.sender_id=%s AND x.recipient_id=%s))'
        read_params = (uid,target,target,uid)
        history = query('SELECT 1 FROM messages x WHERE NOT x.is_hidden AND '+read_sql+' LIMIT 1', read_params, one=True)
        eligible = query('''SELECT 1 WHERE EXISTS (SELECT 1 FROM teams WHERE captain_id=%s)
            OR EXISTS (SELECT 1 FROM matches WHERE organizer_id=%s)''', (target,target), one=True)
        can_send = bool(row['is_active'] and (history or eligible))
        if not (can_send or history):
            abort(403)
    elif kind == 'archived':
        # An active account can read only its own side of a deleted peer's thread.
        read_sql = ('((x.sender_id=%s AND x.recipient_id IS NULL AND x.original_recipient_id=%s) '
                    'OR (x.recipient_id=%s AND x.sender_id IS NULL AND x.original_sender_id=%s))')
        read_params = (uid,target,uid,target)
        if not query('SELECT 1 FROM messages x WHERE NOT x.is_hidden AND '+read_sql+' LIMIT 1', read_params, one=True):
            abort(404)
        row = {'title': 'Deleted user (archived conversation)'}
        can_send = False
    else:
        abort(404)
    if row is None:
        abort(403)
    if request.method == 'POST':
        if not can_send:
            abort(403)
        body = request.form.get('body','').replace('\r\n','\n').strip()  # a line break counts as 1 character
        if not 1<=len(body)<=2000:
            flash('Message must contain 1–2000 characters.', 'error')
        else:
            try:
                # Recheck membership while inserting, so an obsolete page is not authorization.
                if kind == 'team':
                    cur = execute('''INSERT INTO messages (sender_id,team_id,body)
                        SELECT %s,%s,%s FROM team_members WHERE team_id=%s AND user_id=%s FOR KEY SHARE''', (uid,target,body,target,uid))
                elif kind == 'match':
                    cur = execute('''INSERT INTO messages (sender_id,match_id,body)
                        SELECT %s,%s,%s FROM match_participants WHERE match_id=%s AND user_id=%s FOR KEY SHARE''', (uid,target,body,target,uid))
                else:
                    cur = execute('''INSERT INTO messages (sender_id,recipient_id,body)
                        SELECT %s,u.user_id,%s FROM users u WHERE u.user_id=%s AND u.is_active AND
                        (EXISTS (SELECT 1 FROM teams WHERE captain_id=u.user_id) OR
                         EXISTS (SELECT 1 FROM matches WHERE organizer_id=u.user_id) OR
                         EXISTS (SELECT 1 FROM messages x WHERE NOT x.is_hidden AND
                            ((x.sender_id=%s AND x.recipient_id=u.user_id) OR
                             (x.recipient_id=%s AND x.sender_id=u.user_id)))) FOR SHARE OF u''',
                        (uid,body,target,uid,uid))
                if not cur.rowcount:
                    abort(403)
                get_db().commit()
                flash('Message sent.', 'success')
            except psycopg.IntegrityError:
                get_db().rollback()
                flash('Message could not be sent: destination no longer exists.', 'error')
        return redirect(url_for('messages.conversation',kind=kind,target=target))
    page=max(1,min(request.args.get('page',1,type=int),100000))
    # read_sql is selected only from the three fixed literals above, never from user input.
    rows=query('SELECT x.*,COALESCE(u.username, \'Deleted user\') AS username FROM messages x LEFT JOIN users u ON u.user_id=x.sender_id WHERE NOT x.is_hidden AND '+read_sql+' ORDER BY x.sent_at DESC,x.message_id DESC LIMIT 21 OFFSET %s', (*read_params,(page-1)*20))
    return render_template('messages/conversation.html', row=row,rows=rows[:20],more=len(rows)>20,page=page,kind=kind,target=target,can_send=can_send)
