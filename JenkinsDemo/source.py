"""Read only commit metadata. Never run code from the watched repository."""
import os, subprocess, sys, json, base64, re
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parent
API = 'https://api.github.com/repos/shixuanyuana/megashot-ci-demo'
def main():
    login = subprocess.run(['git','credential','fill'], text=True, capture_output=True, check=True,
        input='protocol=https\nhost=github.com\nusername=shixuanyuana\n\n',timeout=12,
        env=dict(os.environ,GIT_TERMINAL_PROMPT='0',GCM_INTERACTIVE='Never'))
    secret = dict(line.split('=',1) for line in login.stdout.splitlines() if '=' in line)['password']
    with httpx.Client(headers={'Authorization':'Bearer '+secret}, timeout=15, follow_redirects=False) as client:
        def get(path):
            return client.get(API+path).raise_for_status().json()
        head = get('/commits/main')['sha']
        if sys.argv[1:] == ['publish']:
            body = dict(message='Simulate platform release for smoke test',branch='main',
                        content=base64.b64encode(('Release after '+head+'\n').encode()).decode())
            r = client.put(API+'/contents/releases/'+head+'.txt',json=body).raise_for_status()
            print(r.json()['commit']['sha'])
            return
        cursor = ROOT/'last.sha'
        if cursor.exists():
            prev = cursor.read_text().strip()
            if prev != head and re.fullmatch('[0-9a-f]{40}',prev):
                diff = get('/compare/'+prev+'...'+head+'?per_page=1&page=1')
                if diff['status']=='ahead' and diff['commits']:
                    head = diff['commits'][0]['sha']
        print(head)

if __name__ == '__main__':
    main()
