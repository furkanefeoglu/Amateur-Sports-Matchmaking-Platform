"""Venue search, administration and Q-02 (Nurhan Aliyev, FR-05/06)."""
from decimal import Decimal, InvalidOperation
import psycopg
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from ..auth import admin_required
from ..cities import CITIES
from ..db import execute, get_db, load_query, query

bp = Blueprint('venues', __name__, url_prefix='/venues')
NAV = [{'label': 'Venues', 'endpoint': 'venues.index', 'show': 'all', 'order': 20},
       {'label': 'Venue popularity (Q-02)', 'endpoint': 'venues.popularity', 'show': 'all', 'order': 61}]

@bp.route('/')
def index():
    city = request.args.get('city', '').strip()
    sport = request.args.get('sport_id', type=int) or 0
    if not 0 <= sport <= 2147483647:
        abort(400)
    page = max(1, min(request.args.get('page', 1, type=int), 100000))
    rows = query('''SELECT v.*, s.name AS sport FROM venues v JOIN sports s USING (sport_id)
        WHERE (%s = '' OR v.city = %s) AND (%s = 0 OR v.sport_id = %s)
        ORDER BY v.name, v.venue_id LIMIT 21 OFFSET %s''', (city, city, sport, sport, (page-1)*20))
    return render_template('venues/venues.html', rows=rows[:20], more=len(rows)>20, page=page,
        city=city, sport=sport, sports=query('SELECT * FROM sports ORDER BY name'),
        cities=query('SELECT DISTINCT city FROM venues ORDER BY city'))

@bp.route('/<int:venue_id>')
def detail(venue_id):
    if not 1 <= venue_id <= 2147483647:
        abort(404)
    row = query('SELECT v.*, s.name AS sport FROM venues v JOIN sports s USING (sport_id) WHERE venue_id=%s', (venue_id,), one=True)
    if row is None:
        abort(404)
    page = max(1, min(request.args.get('page', 1, type=int), 100000))
    matches = query('SELECT match_id,title,start_time,status FROM matches WHERE venue_id=%s AND end_time > CURRENT_TIMESTAMP AND status IN (\'open\',\'full\') ORDER BY start_time, match_id LIMIT 21 OFFSET %s', (venue_id,(page-1)*20))
    return render_template('venues/venue_detail.html', row=row, matches=matches[:20], page=page, more=len(matches)>20)

@bp.route('/new', methods=['GET','POST'])
@bp.route('/<int:venue_id>/edit', methods=['GET','POST'])
@admin_required
def edit(venue_id=None):
    if venue_id is not None and not 1 <= venue_id <= 2147483647:
        abort(404)
    row = query('SELECT * FROM venues WHERE venue_id=%s', (venue_id,), one=True) if venue_id is not None else None
    if venue_id is not None and row is None:
        abort(404)
    if request.method == 'POST':
        try:
            name, address, city, district = [request.form.get(k,'').strip() for k in ('name','address','city','district')]
            sport = int(request.form.get('sport_id',''))
            price = Decimal(request.form.get('hourly_price',''))
            if not (1<=len(name)<=150 and address and city in CITIES and 1<=len(district)<=50 and 1<=sport<=2147483647 and price.is_finite() and 0<=price<=Decimal('99999999.99') and price.as_tuple().exponent>=-2):
                raise ValueError
            values = (sport,name,address,city,district,price,request.form.get('is_indoor')=='on')
            if row is None:
                venue_id = execute('''INSERT INTO venues (sport_id,name,address,city,district,hourly_price,is_indoor)
                    VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING venue_id''', values).fetchone()['venue_id']
            else:
                locked = query('SELECT sport_id FROM venues WHERE venue_id=%s FOR UPDATE', (venue_id,), one=True)
                if locked is None:
                    abort(404)
                if sport != locked['sport_id'] and query('SELECT 1 FROM matches WHERE venue_id=%s LIMIT 1', (venue_id,), one=True):
                    raise ValueError('Cannot change the sport of a venue with matches.')
                execute('UPDATE venues SET sport_id=%s,name=%s,address=%s,city=%s,district=%s,hourly_price=%s,is_indoor=%s WHERE venue_id=%s', (*values,venue_id))
            get_db().commit()
            flash('Venue saved.', 'success')
            return redirect(url_for('venues.detail', venue_id=venue_id))
        except (ValueError, InvalidOperation) as error:
            get_db().rollback()
            flash(str(error) if str(error).startswith('Cannot change') else 'Enter valid venue fields (choose a city from the list) and a non-negative price with up to two decimals.', 'error')
        except psycopg.IntegrityError:
            get_db().rollback()
            flash('Invalid sport or venue data.', 'error')
    return render_template('venues/venue_form.html', row=row, sports=query('SELECT * FROM sports ORDER BY name'), cities=CITIES)

@bp.post('/<int:venue_id>/delete')
@admin_required
def delete(venue_id):
    if not 1 <= venue_id <= 2147483647:
        abort(404)
    try:
        if not execute('DELETE FROM venues WHERE venue_id=%s', (venue_id,)).rowcount:
            abort(404)
        get_db().commit()
        flash('Venue deleted.', 'success')
    except psycopg.IntegrityError:
        get_db().rollback()
        flash('Cannot delete a venue with matches.', 'error')
    return redirect(url_for('venues.index'))

@bp.route('/popularity')
def popularity():
    rows = query(load_query('q2_venue_popularity.sql'))
    annual = query(load_query('q2_venue_revenue_by_year.sql'))
    page = max(1, min(request.args.get('page', 1, type=int), 100000))
    annual_page = max(1, min(request.args.get('annual_page', 1, type=int), 100000))
    # Paginate after the full SQL calculations so ranks and yearly comparisons stay correct.
    start, annual_start = (page-1)*20, (annual_page-1)*20
    return render_template('venues/popularity.html', rows=rows[start:start+20],
        annual=annual[annual_start:annual_start+20], page=page, annual_page=annual_page,
        more=len(rows)>start+20, annual_more=len(annual)>annual_start+20)
