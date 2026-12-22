"""Edge-case tests for sports, venues, messages and Q-02.
Owner: Nurhan Aliyev

    python tests/test_sports_venues_messages.py

Uses DATABASE_URL (or SPORTS_TEST_ADMIN_URL) with CREATEDB permission.
Creates and removes a uniquely named PostgreSQL database, never resets the
configured application database. No mocks, ORM or SQLite. Every check prints
PASS or FAIL; the exit code is nonzero if any check fails.
"""
import os
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import psycopg
from dotenv import load_dotenv
from psycopg import sql as pg_sql
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
results = []
TEST_URL = None


def check(name, test):
    """Evaluate inside the check so an unexpected exception counts as FAIL."""
    try:
        ok = bool(test())
        detail = ''
    except Exception as exc:
        ok = False
        detail = f' ({type(exc).__name__}: {exc})'
    results.append(ok)
    print(f'{"PASS" if ok else "FAIL"}  {name}{detail}')


def sql(statement, params=None):
    with psycopg.connect(TEST_URL, row_factory=dict_row) as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else cur.rowcount


def one(statement, params=None):
    rows = sql(statement, params)
    return next(iter(rows[0].values())) if rows else None


def sql_error(statement, params=None):
    """Always roll back attempted invalid writes, including unexpected successes."""
    try:
        with psycopg.connect(TEST_URL) as conn:
            conn.execute(statement, params)
            conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
            conn.rollback()
        return None
    except psycopg.Error as exc:
        return type(exc).__name__


def client(app, uid=None):
    c = app.test_client()
    if uid is not None:
        # Use the shared session format to isolate authorization from login tests.
        with c.session_transaction() as session:
            session['user_id'] = uid
    return c


def fixture_user(name, role='user'):
    return one('''INSERT INTO users (username,email,password_hash,full_name,city,role)
                  VALUES (%s,%s,%s,%s,'İstanbul',%s) RETURNING user_id''',
               (name, name + '@example.com', generate_password_hash('password123'), name, role))


def fixture_sport(name):
    return one('INSERT INTO sports(name,players_per_side,is_team_sport) VALUES (%s,5,TRUE) RETURNING sport_id', (name,))


def fixture_venue(sport, name, price=400, city='İstanbul'):
    return one('''INSERT INTO venues(sport_id,name,address,city,district,hourly_price)
                  VALUES (%s,%s,'Test address',%s,'Test district',%s) RETURNING venue_id''',
               (sport, name, city, price))


def fixture_match(venue, host, start, status='completed', hours=2, team=None, away=None):
    return one('''INSERT INTO matches(venue_id,organizer_id,title,start_time,end_time,capacity,
                  min_skill,max_skill,status,home_team_id,away_team_id)
                  VALUES (%s,%s,'Test match',%s,%s,10,1,5,%s,%s,%s) RETURNING match_id''',
               (venue, host, start, start + timedelta(hours=hours), status, team, away))


def run_checks(app):
    admin_id = fixture_user('test.admin', 'admin')
    captain = fixture_user('test.captain')
    member = fixture_user('test.member')
    outsider = fixture_user('test.outsider')
    organizer = fixture_user('test.organizer')
    peer = fixture_user('test.peer')
    sport = fixture_sport('Test Football')
    other_sport = fixture_sport('Test Tennis')
    venue = fixture_venue(sport, 'Test Istanbul Court')
    unused = fixture_venue(sport, 'Test Ankara Court', city='Ankara')
    other_venue = fixture_venue(other_sport, 'Test Tennis Court')
    with psycopg.connect(TEST_URL) as conn:
        team = conn.execute('''INSERT INTO teams(sport_id,captain_id,name,city)
                               VALUES (%s,%s,'Test Lions','İstanbul') RETURNING team_id''',
                            (sport, captain)).fetchone()[0]
        for uid in (captain, member, peer):
            conn.execute('INSERT INTO team_members(team_id,user_id) VALUES (%s,%s)', (team,uid))
        away = conn.execute('''INSERT INTO teams(sport_id,captain_id,name,city)
                               VALUES (%s,%s,'Test Eagles','İstanbul') RETURNING team_id''',
                            (sport, organizer)).fetchone()[0]
        conn.execute('INSERT INTO team_members(team_id,user_id) VALUES (%s,%s)', (away,organizer))
    today = one('SELECT CURRENT_DATE')
    old_year = today.year - 3
    first = fixture_match(venue, organizer, datetime(old_year,6,1,10))
    for uid, side in ((organizer,'home'),(member,'away'),(peer,'away')):
        sql('INSERT INTO match_participants(match_id,user_id,side,status) VALUES (%s,%s,%s,\'attended\')', (first,uid,side))
    guest, admin, user, stranger, cap, host = (client(app,uid) for uid in (None,admin_id,member,outsider,captain,organizer))

    print('\n== Sports (FR-04): permissions, constraints and CRUD')
    for path in ('/sports/','/venues/','/venues/popularity',f'/venues/{venue}'):
        check(f'public page {path} loads', lambda p=path: guest.get(p).status_code == 200)
    for path in ('/sports/new','/venues/new'):
        check(f'guest cannot access {path}', lambda p=path: guest.get(p).status_code == 302)
        check(f'normal user cannot access {path}', lambda p=path: user.get(p).status_code == 403)
        check(f'admin can access {path}', lambda p=path: admin.get(p).status_code == 200)
        check(f'normal user cannot POST {path}', lambda p=path: user.post(p).status_code == 403)
    check('case-insensitive, trimmed sport name is unique in PostgreSQL', lambda: sql_error(
        'INSERT INTO sports(name,players_per_side) VALUES (%s,5)', ('  TEST FOOTBALL  ',)) == 'UniqueViolation')
    for name, players in (('',5),('  ',5),('Invalid zero',0),('Invalid negative',-1)):
        check(f'DB rejects invalid sport {name!r}, players={players}', lambda n=name,p=players: sql_error(
            'INSERT INTO sports(name,players_per_side) VALUES (%s,%s)', (n,p)) == 'CheckViolation')
    for name, players in (('',5),('  ',5),('Invalid zero',0),('Invalid negative',-1),('Invalid overflow',32768),('Invalid text','abc'),('x'*51,5),(' test football ',5)):
        def bad_sport(n=name,p=players):
            count = one('SELECT COUNT(*) FROM sports')
            response = admin.post('/sports/new',data={'name':n,'players_per_side':p})
            return response.status_code == 200 and one('SELECT COUNT(*) FROM sports') == count
        check(f'form rejects sport {name!r}, players={players}', bad_sport)
    check('sport creation saves trimmed name and team flag', lambda: admin.post('/sports/new',data={
        'name':'  New sport  ','players_per_side':3,'is_team_sport':'on'}).status_code == 302 and one(
        "SELECT is_team_sport FROM sports WHERE name='New sport' AND players_per_side=3") is True)
    created = one("SELECT sport_id FROM sports WHERE name='New sport'")
    if created is not None:
        check('sport edit saves new player count', lambda: admin.post(f'/sports/{created}/edit',data={
            'name':'New sport','players_per_side':4}).status_code == 302 and one('SELECT players_per_side FROM sports WHERE sport_id=%s',(created,)) == 4)
        check('sport edit clears unchecked team flag', lambda: one('SELECT is_team_sport FROM sports WHERE sport_id=%s',(created,)) is False)
        check('unused sport can be deleted', lambda: admin.post(f'/sports/{created}/delete').status_code == 302 and one('SELECT sport_id FROM sports WHERE sport_id=%s',(created,)) is None)
    check('unknown sport edit returns 404', lambda: admin.get('/sports/2147483647/edit').status_code == 404)
    check('GET cannot delete a sport', lambda: admin.get(f'/sports/{sport}/delete').status_code == 405)
    check('ordinary user cannot delete sport', lambda: user.post(f'/sports/{sport}/delete').status_code == 403)
    check('referenced sport cannot be deleted', lambda: admin.post(f'/sports/{sport}/delete').status_code == 302 and one('SELECT sport_id FROM sports WHERE sport_id=%s',(sport,)) == sport)

    print('\n== Venues (FR-05/06): permissions, constraints, filters and CRUD')
    form = dict(sport_id=sport,name='New venue',address='Test address',city='İstanbul',district='Test',hourly_price='50.25')
    for change in ({'hourly_price':'-1'},{'hourly_price':'NaN'},{'hourly_price':'Infinity'},
                   {'hourly_price':'0.001'},{'hourly_price':'100000000'},{'hourly_price':'abc'},
                   {'sport_id':'2147483647'},{'sport_id':'abc'},{'name':' '},{'address':''},{'city':' '},{'district':''}):
        def bad_venue(c=change):
            count = one('SELECT COUNT(*) FROM venues')
            r = admin.post('/venues/new',data={**form,**c})
            return r.status_code == 200 and one('SELECT COUNT(*) FROM venues') == count
        check(f'venue form rejects {change}', bad_venue)
    for price in ('-1','NaN'):
        check(f'DB rejects price {price}', lambda p=price: sql_error('UPDATE venues SET hourly_price=%s WHERE venue_id=%s',(p,venue)) == 'CheckViolation')
    check('DB rejects unknown venue sport', lambda: sql_error('UPDATE venues SET sport_id=2147483647 WHERE venue_id=%s',(venue,)) == 'ForeignKeyViolation')
    check('admin creates a venue with exact decimal price', lambda: admin.post('/venues/new',data=form).status_code == 302 and one("SELECT hourly_price FROM venues WHERE name='New venue'") == Decimal('50.25'))
    new_venue = one("SELECT venue_id FROM venues WHERE name='New venue'")
    if new_venue is not None:
        check('admin updates unused venue and zero price is allowed', lambda: admin.post(f'/venues/{new_venue}/edit',data={**form,'hourly_price':'0','sport_id':other_sport,'is_indoor':'on'}).status_code == 302 and one('SELECT hourly_price=0 AND is_indoor AND sport_id=%s FROM venues WHERE venue_id=%s',(other_sport,new_venue)) is True)
        check('admin deletes unused venue', lambda: admin.post(f'/venues/{new_venue}/delete').status_code == 302 and one('SELECT venue_id FROM venues WHERE venue_id=%s',(new_venue,)) is None)
    check('cannot delete booked venue', lambda: admin.post(f'/venues/{venue}/delete').status_code == 302 and one('SELECT venue_id FROM venues WHERE venue_id=%s',(venue,)) == venue)
    check('cannot change sport of a booked venue', lambda: admin.post(f'/venues/{venue}/edit',data={**form,'sport_id':other_sport}).status_code == 200 and one('SELECT sport_id FROM venues WHERE venue_id=%s',(venue,)) == sport)
    check('ordinary user cannot edit venue', lambda: user.post(f'/venues/{venue}/edit',data=form).status_code == 403)
    check('ordinary user cannot delete venue', lambda: user.post(f'/venues/{venue}/delete').status_code == 403)
    check('unknown venue returns 404', lambda: guest.get('/venues/2147483647').status_code == 404)
    def filter_check(params, included, excluded):
        r=guest.get('/venues/',query_string=params)
        return r.status_code == 200 and included.encode() in r.data and excluded.encode() not in r.data
    check('city filter excludes other cities', lambda: filter_check({'city':'Ankara'},'Test Ankara Court','Test Istanbul Court'))
    check('sport filter excludes other sports', lambda: filter_check({'sport_id':other_sport},'Test Tennis Court','Test Istanbul Court'))
    check('combined city and sport filters work', lambda: filter_check({'city':'İstanbul','sport_id':sport},'Test Istanbul Court','Test Tennis Court'))
    check('invalid page input is handled', lambda: guest.get('/venues/?page=abc').status_code == 200)

    print('\n== Q-02: historical prices, yearly totals and ranking')
    check('first booking records rate 400', lambda: one('SELECT booked_hourly_price FROM venue_booking_prices WHERE match_id=%s',(first,)) == Decimal('400'))
    sql('UPDATE venues SET hourly_price=600 WHERE venue_id=%s',(venue,))
    second = fixture_match(venue,organizer,datetime(old_year+1,6,1,10))
    check('second booking records new rate 600', lambda: one('SELECT booked_hourly_price FROM venue_booking_prices WHERE match_id=%s',(second,)) == Decimal('600'))
    sql('UPDATE venues SET hourly_price=900 WHERE venue_id=%s',(venue,))
    fixture_match(venue,organizer,datetime(old_year,7,1,10),'cancelled')
    fixture_match(venue,organizer,datetime(old_year,8,1,10),'pending',team=team,away=away)
    fixture_match(venue,organizer,datetime(today.year+1,6,1,10),'open')
    def report():
        return {r['venue_id']:r for r in sql((ROOT/'sql/queries/q2_venue_popularity.sql').read_text(encoding='utf-8'))}
    def annual():
        return {(r['venue_id'],r['revenue_year']):r for r in sql((ROOT/'sql/queries/q2_venue_revenue_by_year.sql').read_text(encoding='utf-8'))}
    check('price change does not rewrite first booking', lambda: one('SELECT booked_hourly_price FROM venue_booking_prices WHERE match_id=%s',(first,)) == Decimal('400'))
    check('revenue uses historical prices: 2*400 + 2*600 = 2000', lambda: report()[venue]['estimated_revenue'] == Decimal('2000'))
    check('cancelled, pending and future matches excluded', lambda: report()[venue]['completed_matches'] == 2 and report()[venue]['hours_booked'] == Decimal('4'))
    check('unused venue appears with zero hours and revenue', lambda: report()[unused]['hours_booked'] == 0 and report()[unused]['estimated_revenue'] == 0)
    check('rank is calculated within each sport', lambda: report()[venue]['rank_within_sport'] == 1 and report()[other_venue]['rank_within_sport'] == 1)
    check('yearly revenue is 800 then 1200', lambda: annual()[(venue,old_year)]['estimated_revenue'] == Decimal('800') and annual()[(venue,old_year+1)]['estimated_revenue'] == Decimal('1200'))
    check('previous year value and difference are correct', lambda: annual()[(venue,old_year+1)]['previous_year_revenue'] == Decimal('800') and annual()[(venue,old_year+1)]['estimated_revenue']-annual()[(venue,old_year+1)]['previous_year_revenue'] == Decimal('400'))
    check('year with no bookings appears with zero revenue', lambda: annual()[(venue,old_year+2)]['estimated_revenue'] == 0)
    check('new booking prices are not marked legacy estimates', lambda: report()[venue]['legacy_estimated_matches'] == 0)
    check('revenue page loads after fixtures', lambda: guest.get('/venues/popularity').status_code == 200)

    print('\n== Messages (FR-17/18): constraints and permissions')
    team_path=f'/messages/team/{team}'
    match_path=f'/messages/match/{first}'
    cap_path=f'/messages/direct/{captain}'
    host_path=f'/messages/direct/{organizer}'
    for path in ('/messages/',team_path,match_path,cap_path):
        check(f'guest cannot access {path}',lambda p=path: guest.get(p).status_code == 302)
    for path in (team_path,match_path):
        check(f'outsider cannot read {path}',lambda p=path: stranger.get(p).status_code == 403)
        check(f'outsider cannot post {path}',lambda p=path: stranger.post(p,data={'body':'Forbidden message'}).status_code == 403)
    check('outsider POSTs did not insert any message',lambda: one("SELECT COUNT(*) FROM messages WHERE body='Forbidden message'") == 0)
    check('DB rejects missing destination',lambda: sql_error('INSERT INTO messages(sender_id,body) VALUES (%s,\'test\')',(member,)) == 'CheckViolation')
    check('DB rejects two destinations',lambda: sql_error('INSERT INTO messages(sender_id,team_id,recipient_id,body) VALUES (%s,%s,%s,\'test\')',(member,team,captain)) == 'CheckViolation')
    check('DB rejects nonexistent recipient',lambda: sql_error('INSERT INTO messages(sender_id,recipient_id,body) VALUES (%s,2147483647,\'test\')',(member,)) == 'ForeignKeyViolation')
    check('DB rejects missing sender',lambda: sql_error('INSERT INTO messages(team_id,body) VALUES (%s,\'test\')',(team,)) == 'NotNullViolation')
    check('DB rejects empty body',lambda: sql_error('INSERT INTO messages(sender_id,team_id,body) VALUES (%s,%s,\'\')',(member,team)) == 'CheckViolation')
    check('DB rejects 2001 characters',lambda: sql_error('INSERT INTO messages(sender_id,team_id,body) VALUES (%s,%s,%s)',(member,team,'x'*2001)) == 'StringDataRightTruncation')
    def send(c,path,body):
        return c.post(path,data={'body':body}).status_code == 302 and one('SELECT COUNT(*) FROM messages WHERE body=%s',(body.strip(),)) == 1
    check('team member can send and read a trimmed message',lambda: send(user,team_path,'  Team hello  ') and b'Team hello' in user.get(team_path).data)
    check('match participant can send and read a message',lambda: send(user,match_path,'Match hello') and b'Match hello' in host.get(match_path).data)
    for body in ('','   ','x'*2001):
        def rejected(b=body):
            count=one('SELECT COUNT(*) FROM messages')
            # a too long text is shown again in the form instead of a redirect, so it is not lost
            return user.post(team_path,data={'body':b}).status_code == (200 if len(b) > 2000 else 302) and one('SELECT COUNT(*) FROM messages') == count
        check(f'form refuses invalid body of length {len(body)}',rejected)
    check('exactly 2000 characters accepted',lambda: send(user,team_path,'x'*2000))
    check('ordinary player cannot initiate DM with unrelated player',lambda: user.post(f'/messages/direct/{outsider}',data={'body':'No direct'}).status_code == 403)
    check('self messaging is rejected',lambda: user.post(f'/messages/direct/{member}',data={'body':'No self'}).status_code == 403)
    check('player can contact captain',lambda: send(user,cap_path,'Captain hello'))
    check('player can contact organizer',lambda: send(user,host_path,'Organizer hello'))
    check('captain can reply to player',lambda: send(cap,f'/messages/direct/{member}','Captain reply') and b'Captain reply' in user.get(cap_path).data)
    check('stranger cannot see private thread body',lambda: b'Captain hello' not in stranger.get(f'/messages/direct/{captain}').data)
    sql("UPDATE messages SET is_hidden=TRUE WHERE body='Team hello'")
    check('hidden message stays in DB but disappears from board',lambda: one("SELECT is_hidden FROM messages WHERE body='Team hello'") is True and b'Team hello' not in user.get(team_path).data)
    check('HTML in messages is escaped',lambda: send(user,team_path,'<script>test</script>') and b'<script>test</script>' not in user.get(team_path).data and b'&lt;script&gt;' in user.get(team_path).data)
    for i in range(21):
        sql('INSERT INTO messages(sender_id,team_id,body) VALUES (%s,%s,%s)',(member,team,f'Pagination marker {i:02d}'))
    check('message pagination separates newest and oldest messages',lambda: b'Pagination marker 20' in user.get(team_path).data and b'Pagination marker 00' not in user.get(team_path).data and b'Pagination marker 00' in user.get(team_path+'?page=2').data)

    print('\n== Message retention after account deletion and membership removal')
    pc=client(app,peer)
    # Direct conversation is created with a captain; both directions are stored.
    check('peer can contact captain',lambda: send(pc,cap_path,'Deleted peer incoming'))
    check('captain can reply to peer',lambda: send(cap,f'/messages/direct/{peer}','Deleted peer outgoing'))
    check('peer can post to team and match boards',lambda: send(pc,team_path,'Peer team history') and send(pc,match_path,'Peer match history'))
    sql('DELETE FROM team_members WHERE team_id=%s AND user_id=%s',(team,peer))
    check('leaving a team preserves old messages but removes access',lambda: b'Peer team history' in user.get(team_path).data and pc.get(team_path).status_code == 403)
    sql('DELETE FROM match_participants WHERE match_id=%s AND user_id=%s',(first,peer))
    check('leaving a match preserves old messages but removes access',lambda: b'Peer match history' in user.get(match_path).data and pc.get(match_path).status_code == 403)
    sql('INSERT INTO messages(sender_id,recipient_id,body,is_hidden) VALUES (%s,%s,\'Hidden archive body\',TRUE)',(peer,captain))
    sql('UPDATE users SET is_active=FALSE WHERE user_id=%s',(peer,))
    check('inactive account thread is readable but cannot receive messages',lambda: b'Deleted peer incoming' in cap.get(f'/messages/direct/{peer}').data and cap.post(f'/messages/direct/{peer}',data={'body':'No inactive'}).status_code == 403)
    sql('DELETE FROM users WHERE user_id=%s',(peer,))
    check('sender deletion preserves message and original sender ID',lambda: one("SELECT sender_id IS NULL AND original_sender_id=%s FROM messages WHERE body='Deleted peer incoming'",(peer,)) is True)
    check('recipient deletion preserves message and original recipient ID',lambda: one("SELECT recipient_id IS NULL AND original_recipient_id=%s FROM messages WHERE body='Deleted peer outgoing'",(peer,)) is True)
    path=f'/messages/archived/{peer}'
    check('surviving participant can find and read archived conversation',lambda: path.encode() in cap.get('/messages/').data and b'Deleted peer incoming' in cap.get(path).data and b'Deleted peer outgoing' in cap.get(path).data)
    check('hidden archived message remains hidden',lambda: b'Hidden archive body' not in cap.get(path).data)
    check('archived conversation cannot receive new messages',lambda: cap.post(path,data={'body':'No archive'}).status_code == 403)
    check('unrelated user cannot access archived conversation',lambda: stranger.get(path).status_code == 404)
    check('deleted account cannot receive direct messages',lambda: cap.post(f'/messages/direct/{peer}',data={'body':'No deleted'}).status_code == 404)
    check('board messages survive deletion of their author',lambda: b'Peer team history' in user.get(team_path).data and b'Peer match history' in user.get(match_path).data)
    a,b=fixture_user('test.botha'),fixture_user('test.bothb')
    sql('INSERT INTO messages(sender_id,recipient_id,body) VALUES (%s,%s,\'Both deleted\')',(a,b))
    sql('DELETE FROM users WHERE user_id IN (%s,%s)',(a,b))
    check('message survives deletion of both accounts',lambda: one("SELECT sender_id IS NULL AND recipient_id IS NULL AND original_sender_id=%s AND original_recipient_id=%s FROM messages WHERE body='Both deleted'",(a,b)) is True)


    print('\n== Additional pagination and invalid-ID checks')
    for kind in ('team','match'):
        path = f'/messages/{kind}/2147483647'
        check(f'nonexistent {kind} board returns 404 for GET and POST',
              lambda p=path: user.get(p).status_code == 404 and user.post(p,data={'body':'No board'}).status_code == 404)
    for path in ('/sports/99999999999999999999/edit','/venues/99999999999999999999',
                 '/venues/99999999999999999999/edit','/messages/team/99999999999999999999',
                 '/messages/direct?target=99999999999999999999'):
        check(f'oversized ID returns 404: {path}', lambda p=path: admin.get(p).status_code == 404)
    for path in ('/sports/99999999999999999999/delete','/venues/99999999999999999999/delete'):
        check(f'oversized delete ID returns 404: {path}',lambda p=path: admin.post(p).status_code == 404)
    check('oversized venue sport filter returns 400',lambda: guest.get('/venues/?sport_id=99999999999999999999').status_code == 400)

    # Add enough rows to exercise every new pager, after the original 117 checks.
    from flask import template_rendered
    for i in range(21):
        fixture_sport(f'Pager sport {i:02d}')
        fixture_venue(sport, f'Pager venue {i:02d}')
        with psycopg.connect(TEST_URL) as conn:
            tid = conn.execute("INSERT INTO teams(sport_id,captain_id,name,city) VALUES (%s,%s,%s,'Test city') RETURNING team_id",
                               (sport,member,f'Pager team {i:02d}')).fetchone()[0]
            conn.execute('INSERT INTO team_members(team_id,user_id) VALUES (%s,%s)',(tid,member))
        mid = fixture_match(unused,organizer,datetime.combine(today+timedelta(days=i+1),datetime.min.time()),'open')
        sql("INSERT INTO match_participants(match_id,user_id,side) VALUES (%s,%s,'away')",(mid,member))
    # Use existing hashed test credentials for bulk fixtures; no real accounts are involved.
    for category in ('contact','inactive','archived'):
        peers = sql("""INSERT INTO users(username,email,password_hash,full_name,city,is_active)
            SELECT %s || i, %s || i || '@example.com', password_hash, 'Pager peer', 'Test city', TRUE
            FROM users CROSS JOIN generate_series(1,21) AS i WHERE user_id=%s RETURNING user_id""",
            (f'pager.{category}.',f'pager.{category}.',member))
        for row in peers:
            pid = row['user_id']
            sql("INSERT INTO messages(sender_id,recipient_id,body) VALUES (%s,%s,'Pager fixture')",(member,pid))
            if category == 'inactive':
                sql('UPDATE users SET is_active=FALSE WHERE user_id=%s',(pid,))
            elif category == 'archived':
                sql('DELETE FROM users WHERE user_id=%s',(pid,))

    def page_context(c,path):
        captured=[]
        def record(sender,template,context,**extra):
            captured.append(context)
        with template_rendered.connected_to(record,app):
            response=c.get(path)
        assert response.status_code == 200 and captured
        return response,captured[-1]

    def page_split(c,path,key,identity,param='page'):
        first_response,first=page_context(c,path)
        second_response,second=page_context(c,path+'?'+param+'=2')
        a=[identity(row) for row in first[key]]
        b=[identity(row) for row in second[key]]
        return (len(a)==20 and 0<len(b)<=20 and not set(a)&set(b)
                and (param+'=2').encode() in first_response.data
                and b'Previous' in second_response.data)

    check('sports list has 20 rows per page',lambda: page_split(guest,'/sports/','sports',lambda r:r['sport_id']))
    check('upcoming matches have 20 rows per page',lambda: page_split(guest,f'/venues/{unused}','matches',lambda r:r['match_id']))
    check('Q-02 ranking has 20 rows per page',lambda: page_split(guest,'/venues/popularity','rows',lambda r:r['venue_id']))
    check('Q-02 yearly report has 20 rows per page',lambda: page_split(guest,'/venues/popularity','annual',lambda r:(r['venue_id'],r['revenue_year']),'annual_page'))
    for key,id_key in (('teams','team_id'),('matches','match_id'),('contacts','user_id'),('archived','peer_id'),('inactive','user_id')):
        check(f'messages index paginates {key} independently',lambda k=key,i=id_key: page_split(user,'/messages/',k,lambda r:r[i],k+'_page'))
    check('Q-02 page two retains full-query ranks and yearly comparisons',lambda:
          page_context(guest,'/venues/popularity?page=2&annual_page=2')[1]['rows'] == list(report().values())[20:40]
          and page_context(guest,'/venues/popularity?page=2&annual_page=2')[1]['annual'] == list(annual().values())[20:40])
    check('invalid page input does not crash new pagers',lambda: all(c.get(p).status_code==200 for c,p in (
        (guest,'/sports/?page=abc'),(guest,f'/venues/{unused}?page=-1'),
        (guest,'/venues/popularity?page=abc&annual_page=-1'),(user,'/messages/?teams_page=abc&contacts_page=-1'))))


def main():
    global TEST_URL
    load_dotenv(ROOT/'.env')
    base=os.environ.get('SPORTS_TEST_ADMIN_URL') or os.environ.get('DATABASE_URL')
    if not base:
        print('FAIL  Set DATABASE_URL in .env, or SPORTS_TEST_ADMIN_URL.')
        return 1
    info=psycopg.conninfo.conninfo_to_dict(base)
    info.update(dbname='postgres',connect_timeout='5',options='-c statement_timeout=20000 -c lock_timeout=15000')
    admin_url=psycopg.conninfo.make_conninfo(**info)
    dbname='sports_messages_test_'+uuid4().hex[:16]
    created=False
    previous_url=os.environ.get('DATABASE_URL')
    try:
        with psycopg.connect(admin_url,autocommit=True) as conn:
            conn.execute(pg_sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(pg_sql.Identifier(dbname)))
        created=True
        info['dbname']=dbname
        TEST_URL=psycopg.conninfo.make_conninfo(**info)
        print(f'Created isolated database: {dbname}')
        with psycopg.connect(TEST_URL) as conn:
            for path in sorted((ROOT/'sql/tables').glob('[0-9][0-9]_*.sql')):
                conn.execute(path.read_text(encoding='utf-8'))
        os.environ['DATABASE_URL']=TEST_URL
        from app import create_app
        app=create_app()
        app.config.update(TESTING=True,SECRET_KEY='sports-venue-message-tests')
        app.logger.disabled=True
        run_checks(app)
    except Exception as exc:
        results.append(False)
        print(f'FAIL  Test setup or fixture operation: {type(exc).__name__}: {exc}')
    finally:
        if previous_url is None:
            os.environ.pop('DATABASE_URL',None)
        else:
            os.environ['DATABASE_URL']=previous_url
        if created:
            try:
                with psycopg.connect(admin_url,autocommit=True) as conn:
                    conn.execute(pg_sql.SQL('DROP DATABASE {} WITH (FORCE)').format(pg_sql.Identifier(dbname)))
                print(f'Removed isolated database: {dbname}')
            except Exception as exc:
                results.append(False)
                print(f'FAIL  Could not remove {dbname}: {type(exc).__name__}: {exc}')
    passed=sum(results)
    print(f'\n{passed}/{len(results)} checks passed.')
    return 0 if results and all(results) else 1


if __name__=='__main__':
    sys.exit(main())
