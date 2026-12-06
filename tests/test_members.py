"""Free accounts: visitors see teasers only, members and the team see everything; sign-ups are recorded."""
import os, sys, tempfile

TMP = tempfile.mkdtemp(prefix='grants-members-test-')
os.environ.setdefault('GRANTS_DB_PATH', os.path.join(TMP, 'grants.db'))
os.environ['ENABLE_SCHEDULER'] = '0'
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'app'))
import app as appmod  # noqa: E402

appmod.app.config['SESSION_COOKIE_SECURE'] = False


def seed():
    conn = appmod.get_db()
    conn.execute("""INSERT OR IGNORE INTO grants (grant_id,title,donor,slug,description,full_text,apply_url,status,deadline_iso)
                    VALUES ('mtest','MTEST grant','MTEST Funder','mtest-slug','secret summary','secret full text','https://funder.example/a','active','2099-01-01')""")
    conn.commit(); conn.close()


def client():
    seed()
    return appmod.app.test_client()


def test_visitor_sees_teaser_only():
    c = client()
    assert c.get('/').status_code == 200
    d = c.get('/api/grant/mtest-slug').get_json()
    assert d['locked'] is True and d['title'] == 'MTEST grant'
    assert 'full_text' not in d and 'description' not in d and 'apply_url' not in d
    g = c.get('/api/grants?search=MTEST').get_json()['grants'][0]
    assert 'full_text' not in g and 'apply_url' not in g
    assert c.get('/api/me').get_json()['role'] is None
    assert c.get('/api/admin/members').status_code == 401
    assert c.post('/api/run-scraper', json={}).status_code == 401
    o = c.get('/api/overview').get_json()
    assert o['runs'] == [] and o['health'] == {}


def test_signup_unlocks_and_is_recorded():
    c = client()
    bad = c.post('/api/signup', json={'name': 'A', 'email': 'x', 'kind': 'individual', 'country': 'Rwanda', 'password': '12345678'})
    assert bad.status_code == 400
    r = c.post('/api/signup', json={'name': 'Jane Doe', 'email': 'Jane@Example.org', 'kind': 'organisation', 'org_name': 'Hope NGO',
                                    'org_type': 'NGO / non-profit', 'country': 'Kenya', 'password': 'longpassword'},
               headers={'CF-IPCountry': 'KE'})
    assert r.status_code == 200
    me = c.get('/api/me').get_json()
    assert me['role'] == 'member' and me['member']['org_name'] == 'Hope NGO'
    d = c.get('/api/grant/mtest-slug').get_json()
    assert d['full_text'] == 'secret full text' and d['apply_url'].startswith('https://funder')
    assert c.get('/api/admin/members').status_code == 401          # members are not the team
    dup = c.post('/api/signup', json={'name': 'Jane', 'email': 'jane@example.org', 'kind': 'individual', 'country': 'Kenya', 'password': 'longpassword'})
    assert dup.status_code == 409
    c2 = appmod.app.test_client()
    assert c2.post('/api/signin', json={'email': 'jane@example.org', 'password': 'wrong-one'}).status_code == 401
    assert c2.post('/api/signin', json={'email': 'jane@example.org', 'password': 'longpassword'}).status_code == 200
    assert c2.get('/api/me').get_json()['role'] == 'member'


def test_honeypot_creates_nothing():
    c = client()
    c.post('/api/signup', json={'name': 'Bot', 'email': 'bot@spam.com', 'kind': 'individual', 'country': 'Kenya', 'password': 'longpassword', 'website': 'x'})
    conn = appmod.get_db()
    assert conn.execute("SELECT COUNT(*) FROM members WHERE email='bot@spam.com'").fetchone()[0] == 0
    conn.close()


def test_team_sees_signups_and_csv():
    c = client()
    c.post('/login', data={'password': appmod.SITE_PASSWORD})
    d = c.get('/api/admin/members').get_json()
    row = [m for m in d['members'] if m['email'] == 'jane@example.org'][0]
    assert row['country'] == 'Kenya' and row['ip_country'] == 'KE' and row['kind'] == 'organisation'
    assert 'password_hash' not in row
    csv = c.get('/api/admin/members.csv')
    assert csv.status_code == 200 and b'jane@example.org' in csv.data and b'password' not in csv.data
    assert c.get('/admin/members').status_code == 200


def test_app_users_counted():
    c = client()
    c.get('/api/public/v1/stats', headers={'CF-Connecting-IP': '203.0.113.5'})
    c.get('/api/public/v1/grants', headers={'CF-Connecting-IP': '203.0.113.5'})
    c.get('/api/public/v1/stats', headers={'CF-Connecting-IP': '203.0.113.6'})
    conn = appmod.get_db()
    n = conn.execute("SELECT COUNT(*), SUM(hits) FROM api_users").fetchone()
    raw = conn.execute("SELECT COUNT(*) FROM api_users WHERE who LIKE '203.%'").fetchone()[0]
    conn.close()
    assert n[0] == 2 and n[1] == 3 and raw == 0
