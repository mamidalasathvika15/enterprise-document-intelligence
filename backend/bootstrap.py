"""Interactive one-time local admin setup; passwords never passed on command line."""
from getpass import getpass
from .config import Settings
from .security import Workspace

def main():
    ws=Workspace(Settings.from_env().data_dir)
    if ws.has_users():
        print('Workspace account already configured.'); return
    print('Create your V3 administrator account. Use a unique password (12+ characters).')
    user=input('Username [admin]: ').strip() or 'admin'
    pw=getpass('Password: ')
    if pw!=getpass('Confirm password: '): raise SystemExit('Passwords do not match. Run the launcher again.')
    try: ws.create_user(user,pw,'admin',bootstrap=True)
    except ValueError as exc: raise SystemExit(str(exc))
    print('Administrator created. Sign in with this username and password.')
if __name__=='__main__': main()
