"""Sports administration (Nurhan Aliyev, FR-04)."""
import psycopg
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from ..auth import admin_required
from ..db import execute, get_db, query

bp = Blueprint('sports', __name__, url_prefix='/sports')
NAV = [{'label': 'Sports (admin)', 'endpoint': 'sports.index', 'show': 'admin', 'order': 81}]

@bp.route('/')
def index():
    page = max(1, min(request.args.get('page', 1, type=int), 100000))
    rows = query('SELECT * FROM sports ORDER BY name, sport_id LIMIT 21 OFFSET %s', ((page-1)*20,))
    return render_template('sports/sports.html', sports=rows[:20], page=page, more=len(rows)>20)

@bp.route('/new', methods=['GET', 'POST'])
@bp.route('/<int:sport_id>/edit', methods=['GET', 'POST'])
@admin_required
def edit(sport_id=None):
    if sport_id is not None and not 1 <= sport_id <= 2147483647:
        abort(404)
    row = query('SELECT * FROM sports WHERE sport_id = %s', (sport_id,), one=True) if sport_id is not None else None
    if sport_id is not None and row is None:
        abort(404)
    if request.method == 'POST':
        try:
            name = request.form.get('name', '').strip()
            players = int(request.form.get('players_per_side', ''))
            if not 1 <= len(name) <= 50 or not 1 <= players <= 32767:
                raise ValueError
            values = (name, players, request.form.get('is_team_sport') == 'on')
            if row is not None and not values[2] and query('SELECT 1 FROM teams WHERE sport_id=%s LIMIT 1', (sport_id,), one=True):
                raise ValueError('Cannot make this an individual sport while teams exist for it.')
            if row is None:
                execute('INSERT INTO sports (name, players_per_side, is_team_sport) VALUES (%s, %s, %s)', values)
            else:
                execute('UPDATE sports SET name=%s, players_per_side=%s, is_team_sport=%s WHERE sport_id=%s', (*values, sport_id))
            get_db().commit()
            flash('Sport saved.', 'success')
            return redirect(url_for('sports.index'))
        except ValueError as error:
            flash(str(error) if str(error).startswith('Cannot') else 'Enter a name (1–50 characters) and a positive player count up to 32767.', 'error')
        except psycopg.IntegrityError:
            get_db().rollback()
            flash('Sport name already exists or a database constraint was violated.', 'error')
    return render_template('sports/sport_form.html', row=row)

@bp.post('/<int:sport_id>/delete')
@admin_required
def delete(sport_id):
    if not 1 <= sport_id <= 2147483647:
        abort(404)
    # user_sport_profiles would be deleted with the sport (ON DELETE CASCADE), so check it first
    if query('SELECT 1 FROM user_sport_profiles WHERE sport_id=%s LIMIT 1', (sport_id,), one=True):
        flash('Cannot delete a sport that players have in their profiles.', 'error')
        return redirect(url_for('sports.index'))
    try:
        if not execute('DELETE FROM sports WHERE sport_id=%s', (sport_id,)).rowcount:
            abort(404)
        get_db().commit()
        flash('Sport deleted.', 'success')
    except psycopg.IntegrityError:
        get_db().rollback()
        flash('Cannot delete a sport referenced by a venue or team.', 'error')
    return redirect(url_for('sports.index'))
