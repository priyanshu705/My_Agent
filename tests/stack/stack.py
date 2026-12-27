"""A small, real Supabase for tests: Postgres 16, PostgREST and Supabase Auth with a mailbox, behind one address like the hosted one.

    STACK_DIR=<new folder of user postgres> AUTH_BIN=.../auth AUTH_MIGRATIONS=.../migrations POSTGREST_BIN=.../postgrest \\
        python tests/stack/stack.py up      (as root; `down` stops it)

Writes env.json (STACK_OUT, default: this folder) for SAAS_STACK. Sent emails are at <SUPABASE_URL>/_mail. For tests only: the keys are public.
The two programs come from the images public.ecr.aws/supabase/gotrue and public.ecr.aws/supabase/postgrest, see .github/workflows/ci.yml.
Needs: pip install aiosmtpd pyjwt httpx"""
import os,sys,json,time,subprocess,signal
from pathlib import Path
import jwt
D=Path(os.environ.get("STACK_DIR","/var/lib/postgresql/stack")); HERE=Path(__file__).parent
SECRET="super-secret-jwt-token-with-at-least-32-characters-long"; BASE=int(os.environ.get("PORT_BASE","5550")); PG,GW,PGR,AUTH,SMTP=range(BASE,BASE+5); OUT=Path(os.environ.get("STACK_OUT",HERE)); OUT.mkdir(exist_ok=True)
key=lambda role:jwt.encode({"role":role,"iss":"supabase","exp":4102444800},SECRET,algorithm="HS256")
ANON,SERVICE=key("anon"),key("service_role"); B="/usr/lib/postgresql/16/bin"
def psql(sql,db="postgres",file=None):
    return subprocess.run(["psql","-q","-h","127.0.0.1","-p",str(PG),"-U","postgres","-d",db,"-v","ON_ERROR_STOP=1",*(["-f",file] if file else ["-c",sql])],capture_output=True,text=True)
def sh_pg(c): subprocess.run(["su","postgres","-s","/bin/bash","-c",c],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
MAILS=[]
def serve():
    """gateway + mailbox in this process"""
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    import http.client
    from aiosmtpd.controller import Controller
    from email import message_from_bytes
    class Box:
        async def handle_DATA(self,s,ses,env):
            m=message_from_bytes(env.content); body=(m.get_payload(decode=True) or b"").decode() if not m.is_multipart() else "".join((p.get_payload(decode=True) or b"").decode() for p in m.walk() if not p.is_multipart())
            MAILS.append({"to":env.rcpt_tos[0],"subject":m["subject"],"body":body}); return "250 OK"
    Controller(Box(),hostname="127.0.0.1",port=SMTP).start()
    class H(BaseHTTPRequestHandler):
        protocol_version="HTTP/1.1"
        def log_message(s,*a):pass
        def go(s):
            n=int(s.headers.get("content-length") or 0); body=s.rfile.read(n) if n else None
            if s.path.startswith("/_mail"):
                out=json.dumps(MAILS).encode(); s.send_response(200); s.send_header("content-length",str(len(out))); s.end_headers(); s.wfile.write(out); return
            port,path=(PGR,s.path[8:]) if s.path.startswith("/rest/v1") else (AUTH,s.path[8:]) if s.path.startswith("/auth/v1") else (None,None)
            if not port or (port==PGR and s.headers.get("apikey") not in (ANON,SERVICE)): s.send_response(401); s.send_header("content-length","0"); s.end_headers(); return
            h={k:v for k,v in s.headers.items() if k.lower() not in("host","connection","content-length")}
            c=http.client.HTTPConnection("127.0.0.1",port,timeout=30); c.request(s.command,path or "/",body=body,headers=h); r=c.getresponse(); out=r.read()
            s.send_response(r.status)
            for k,v in r.getheaders():
                if k.lower() not in("transfer-encoding","connection","content-length","date","server"): s.send_header(k,v)
            s.send_header("content-length",str(len(out))); s.end_headers(); s.wfile.write(out); c.close()
        do_GET=do_POST=do_PATCH=do_DELETE=do_PUT=do_HEAD=go
    class S(ThreadingHTTPServer): request_queue_size=256; daemon_threads=True
    S(("127.0.0.1",GW),H).serve_forever()
def up():
    sh_pg(f"{B}/initdb -D {D} -A trust"); sh_pg(f"{B}/pg_ctl -D {D} -o '-p {PG} -c listen_addresses=127.0.0.1 -c max_connections=300 -c fsync=off' -w start")
    r=psql("""create role anon nologin; create role authenticated nologin; create role service_role nologin bypassrls; create role authenticator login noinherit; grant anon,authenticated,service_role to authenticator;
    create role supabase_auth_admin login createrole; create schema auth authorization supabase_auth_admin; alter role supabase_auth_admin set search_path=auth; grant usage on schema public to anon,authenticated,service_role;
    grant all on database postgres to supabase_auth_admin;
    alter default privileges in schema public grant all on tables to anon,authenticated,service_role; alter default privileges in schema public grant all on sequences to anon,authenticated,service_role; alter default privileges in schema public grant execute on functions to anon,authenticated,service_role;"""); assert not r.returncode,r.stderr
    env={**os.environ,"GOTRUE_DB_DRIVER":"postgres","DATABASE_URL":f"postgres://supabase_auth_admin@127.0.0.1:{PG}/postgres?sslmode=disable","GOTRUE_DB_DATABASE_URL":f"postgres://supabase_auth_admin@127.0.0.1:{PG}/postgres?sslmode=disable",
      "GOTRUE_DB_MIGRATIONS_PATH":os.environ["AUTH_MIGRATIONS"],"GOTRUE_API_HOST":"127.0.0.1","PORT":str(AUTH),"GOTRUE_API_PORT":str(AUTH),"API_EXTERNAL_URL":f"http://127.0.0.1:{GW}/auth/v1","GOTRUE_SITE_URL":os.environ.get("SITE","http://127.0.0.1:3112"),"GOTRUE_URI_ALLOW_LIST":"http://127.0.0.1:**",
      "GOTRUE_JWT_SECRET":SECRET,"GOTRUE_JWT_EXP":"3600","GOTRUE_JWT_AUD":"authenticated","GOTRUE_JWT_DEFAULT_GROUP_NAME":"authenticated","GOTRUE_JWT_ADMIN_ROLES":"service_role,supabase_admin","GOTRUE_EXTERNAL_EMAIL_ENABLED":"true","GOTRUE_MAILER_AUTOCONFIRM":"false",
      "GOTRUE_SMTP_HOST":"127.0.0.1","GOTRUE_SMTP_PORT":str(SMTP),"GOTRUE_SMTP_ADMIN_EMAIL":"noreply@example.com","GOTRUE_SMTP_MAX_FREQUENCY":"1s","GOTRUE_RATE_LIMIT_EMAIL_SENT":"100000","GOTRUE_PASSWORD_MIN_LENGTH":"8","GOTRUE_LOG_LEVEL":"warn","GOTRUE_MAILER_URLPATHS_CONFIRMATION":"/auth/v1/verify","GOTRUE_MAILER_URLPATHS_RECOVERY":"/auth/v1/verify","GOTRUE_MAILER_URLPATHS_EMAIL_CHANGE":"/auth/v1/verify","GOTRUE_MAILER_URLPATHS_INVITE":"/auth/v1/verify"}
    a=os.environ["AUTH_BIN"]; log=open(OUT/"stack.log","w")
    m=subprocess.run([a,"migrate"],env=env,cwd=str(OUT),capture_output=True,text=True); assert not m.returncode,m.stdout[-800:]+m.stderr[-800:]
    psql("grant usage on schema auth to anon,authenticated,service_role;")
    for f in sorted(Path(os.environ.get("MIGRATIONS",HERE.parent.parent/"cloud/migrations")).glob("*.sql")): r=psql("",file=str(f)); assert not r.returncode,(f.name,r.stderr)
    P=[subprocess.Popen([a],env=env,stdout=log,stderr=log,cwd=str(OUT)),
       subprocess.Popen([os.environ["POSTGREST_BIN"]],env={**os.environ,"PGRST_DB_URI":f"postgres://authenticator@127.0.0.1:{PG}/postgres","PGRST_DB_SCHEMAS":"public","PGRST_DB_ANON_ROLE":"anon","PGRST_JWT_SECRET":SECRET,"PGRST_SERVER_PORT":str(PGR),"PGRST_DB_POOL":"40","PGRST_DB_MAX_ROWS":"1000"},stdout=log,stderr=log)]
    P.append(subprocess.Popen([sys.executable,__file__,"serve"],stdout=log,stderr=log))
    (OUT/"pids").write_text("\n".join(str(p.pid) for p in P)); (OUT/"env.json").write_text(json.dumps({"SUPABASE_URL":f"http://127.0.0.1:{GW}","SUPABASE_SERVICE_KEY":SERVICE,"SUPABASE_ANON_KEY":ANON}))
    import httpx
    for u,h in((f"http://127.0.0.1:{GW}/auth/v1/health",{}),(f"http://127.0.0.1:{GW}/rest/v1/",{"apikey":SERVICE,"Authorization":"Bearer "+SERVICE})):
        for _ in range(60):
            try:
                if httpx.get(u,headers=h).status_code==200: break
            except Exception: pass
            time.sleep(.25)
        else: raise SystemExit("not up: "+u)
    print("up")
def down():
    for p in (OUT/"pids").read_text().split():
        try: os.kill(int(p),signal.SIGTERM)
        except ProcessLookupError: pass
    sh_pg(f"{B}/pg_ctl -D {D} -m immediate stop"); print("down")
if __name__=="__main__": {"up":up,"down":down,"serve":serve}[sys.argv[1]]()
