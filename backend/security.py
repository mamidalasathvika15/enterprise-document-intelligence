"""Local workspace identity and SQLite persistence. No default credentials."""
import base64, hashlib, hmac, json, secrets, sqlite3, time, re
from contextlib import contextmanager
from pathlib import Path


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def unb64(data):
    return base64.urlsafe_b64decode(data + '=' * (-len(data) % 4))


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600_000).hex()


class Workspace:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / 'workspace.sqlite3'
        with self.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, salt TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','reader')));
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY, username TEXT NOT NULL, mode TEXT NOT NULL, question TEXT NOT NULL, result TEXT NOT NULL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS metrics(id INTEGER PRIMARY KEY, username TEXT NOT NULL, operation TEXT NOT NULL, latency_ms REAL NOT NULL, ok INTEGER NOT NULL, prompt_tokens INTEGER, output_tokens INTEGER, created REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS chat_owner ON chats(username,mode,id);''')
            db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)', ('jwt_secret', secrets.token_hex(32)))
            self.secret = bytes.fromhex(db.execute('SELECT value FROM settings WHERE key=?', ('jwt_secret',)).fetchone()[0])

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def has_users(self):
        with self.db() as db:
            return bool(db.execute('SELECT 1 FROM users LIMIT 1').fetchone())

    def create_user(self, username, password, role, bootstrap=False):
        username = username.strip().lower()
        if not re.fullmatch(r'[a-z0-9_.-]{3,40}', username):
            raise ValueError('Username must be 3–40 letters, digits, dots, underscores or hyphens.')
        if not 12 <= len(password) <= 128:
            raise ValueError('Password must be 12–128 characters.')
        if role not in ('admin','reader'):
            raise ValueError('Invalid role.')
        salt = secrets.token_bytes(16)
        digest = password_hash(password, salt)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if bootstrap and db.execute('SELECT 1 FROM users LIMIT 1').fetchone():
                raise ValueError('Workspace already initialized.')
            try:
                db.execute('INSERT INTO users VALUES (?,?,?,?)',(username,salt.hex(),digest,role))
            except sqlite3.IntegrityError as exc:
                raise ValueError('Username already exists.') from exc
        return {'username':username,'role':role}

    def authenticate(self, username, password):
        username = username.strip().lower()
        with self.db() as db:
            row = db.execute('SELECT * FROM users WHERE username=?',(username,)).fetchone()
        salt = bytes.fromhex(row['salt']) if row else bytes(16)
        digest = password_hash(password,salt)
        if not row or not hmac.compare_digest(digest,row['password']):
            return None
        return {'username':username,'role':row['role']}

    def token(self,user):
        head=b64(b'{"alg":"HS256","typ":"JWT"}')
        payload=b64(json.dumps({'sub':user['username'],'iss':'edia-v3','iat':int(time.time()),'exp':int(time.time())+8*3600},separators=(',',':')).encode())
        body=f'{head}.{payload}'
        return body+'.'+b64(hmac.digest(self.secret,body.encode(),'sha256'))

    def verify(self, token):
        try:
            if len(token)>4096: return None
            head,payload,sig=token.split('.')
            if not hmac.compare_digest(hmac.digest(self.secret,f'{head}.{payload}'.encode(),'sha256'),unb64(sig)): return None
            if json.loads(unb64(head)) != {'alg':'HS256','typ':'JWT'}: return None
            data=json.loads(unb64(payload))
            if data['iss']!='edia-v3' or type(data['exp']) is not int or data['exp']<=time.time(): return None
            if not isinstance(data['sub'],str): return None
            with self.db() as db:
                row=db.execute('SELECT username,role FROM users WHERE username=?',(data['sub'],)).fetchone()
            return dict(row) if row else None
        except (ValueError,TypeError,KeyError,UnicodeError,AttributeError):
            return None

    def chats(self,username,mode,limit=100):
        with self.db() as db:
            rows=db.execute('SELECT question,result FROM chats WHERE username=? AND mode=? ORDER BY id DESC LIMIT ?',(username,mode,limit)).fetchall()
        return [{'question':r['question'],'result':json.loads(r['result'])} for r in reversed(rows)]

    def save_chat(self,username,mode,question,result):
        with self.db() as db:
            db.execute('INSERT INTO chats(username,mode,question,result,created) VALUES (?,?,?,?,?)',(username,mode,question,json.dumps(result,ensure_ascii=False),time.time()))

    def clear(self,username,mode):
        with self.db() as db:
            db.execute('DELETE FROM chats WHERE username=? AND mode=?',(username,mode))

    def record(self,username,operation,ms,ok,tokens):
        with self.db() as db:
            db.execute('INSERT INTO metrics(username,operation,latency_ms,ok,prompt_tokens,output_tokens,created) VALUES (?,?,?,?,?,?,?)',(username,operation,ms,int(ok),tokens.get('prompt'),tokens.get('output'),time.time()))

    def metrics(self,username=None):
        with self.db() as db:
            sql='SELECT operation,latency_ms,ok,prompt_tokens,output_tokens,created FROM metrics'
            rows=db.execute(sql+(' WHERE username=?' if username else '')+' ORDER BY id DESC LIMIT 500', (username,) if username else ()).fetchall()
        return [dict(r) for r in rows]
