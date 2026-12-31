"""Puts index.html inside engine.py to make the one-file app, tubesaver.py."""
p=open('index.html').read(); assert "'''" not in p
s=open('engine.py').read().replace('@@PAGE@@',p,1)
compile(s,'tubesaver.py','exec')
open('tubesaver.py','w', encoding='utf-8', newline='\n').write(s)

# Keep the Windows bootstrap tied to the exact file served by Pages.
import hashlib, re
from pathlib import Path
installer = Path('TubeSaver-Setup.cmd')
digest = hashlib.sha256(Path('tubesaver.py').read_bytes()).hexdigest()
source = re.sub(r"(?<=\.Hash -ne ')[^']+", digest, installer.read_text())
installer.write_bytes(source.replace('\n', '\r\n').encode('ascii'))
