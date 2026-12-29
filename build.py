"""Puts index.html inside engine.py to make the one-file app, tubesaver.py."""
p=open('index.html').read(); assert "'''" not in p
s=open('engine.py').read().replace('@@PAGE@@',p,1)
compile(s,'tubesaver.py','exec')
open('tubesaver.py','w').write(s)
