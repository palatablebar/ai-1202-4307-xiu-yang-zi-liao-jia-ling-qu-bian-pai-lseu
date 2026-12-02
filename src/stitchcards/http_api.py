import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import os
from secrets import compare_digest
from urllib.parse import urlsplit

from .desk import principal
from .domain import ROUTE
from .primitives import Problem, decode, record, stable


LIMIT = 512 * 1024
LOG = logging.getLogger(__name__)


def authorized(header, *, write=False):
    if not header:
        if write:
            raise Problem('OPERATOR_TOKEN_REQUIRED', status=401)
        return principal('reader','anonymous')
    kind, _, value = header.partition(' ')
    if kind == 'Bearer' and value.isascii():
        for role in ('operator','reviewer','reader'):
            token = os.environ.get(f'SERVICE_{role.upper()}_TOKEN')
            if token and token.isascii() and compare_digest(value,token):
                if write and role != 'operator':
                    raise Problem('OPERATOR_ROLE_REQUIRED', status=403)
                return principal(role,'http-'+role)
    raise Problem('INVALID_BEARER_TOKEN', status=401)


OPERATORS = {'/api/import':'stage','/api/publish':'release','/api/rollback':'restore','/api/signals':'update'}
ROUTES = {'/healthz':'health','/api/state':'inspect'}
LOOKUPS = {ROUTE:'lookup',ROUTE+'/batch':'lookup_many'}


def inventory():
    listing = ['GET /routes']
    listing.extend('GET '+path for path in ROUTES)
    listing.extend('POST '+path for path in LOOKUPS)
    restricted = ['POST '+path for path in OPERATORS]
    return {'reads':listing,'operator':restricted}


def dispatch(desk, method, path, data=None, authorization=None):
    if (method,path)==('GET','/routes'):
        return 200,inventory()
    if method == 'POST' and path in LOOKUPS:
        viewing = authorized(authorization)
        result = getattr(desk,LOOKUPS[path])(record(data,'body'),viewing)
        return 200,result
    if method == 'GET' and path in ROUTES:
        if ROUTES[path]=='inspect':
            authorized(authorization,write=True)
        action = getattr(desk,ROUTES[path])
        return 200,action()
    if method == 'POST' and path in OPERATORS:
        authorized(authorization,write=True)
        action = getattr(desk,OPERATORS[path])
        return 200,action(record(data,'body'))
    known = path in ROUTES or path in OPERATORS or path in LOOKUPS or path=='/routes'
    raise Problem('METHOD_NOT_ALLOWED' if known else 'ROUTE_NOT_FOUND',status=405 if known else 404)


def request_handler(desk):
    class Exchange(BaseHTTPRequestHandler):
        timeout = 8

        def read_content(self):
            info = self.headers
            if info.get_content_type()!='application/json' or info.get('Transfer-Encoding'):
                raise Problem('APPLICATION_JSON_REQUIRED',status=415)
            advertised = info.get_all('Content-Length',[])
            amount = int(advertised[0]) if len(advertised)==1 and re.fullmatch(r'[0-9]{1,8}',advertised[0]) else None
            if amount is None:
                raise Problem('VALID_CONTENT_LENGTH_REQUIRED',status=411)
            if amount == 0 or amount > LIMIT:
                raise Problem('PAYLOAD_TOO_LARGE_OR_EMPTY',status=413)
            raw = self.rfile.read(amount)
            if len(raw) != amount:
                raise Problem('INCOMPLETE_REQUEST')
            return decode(raw)

        def do_POST(self):
            self.respond(True)

        def do_GET(self):
            self.respond(False)

        def respond(self, needs_body):
            try:
                content = self.read_content() if needs_body else None
                path = urlsplit(self.path).path
                status,response = dispatch(desk,self.command,path,content,self.headers.get('Authorization'))
            except Problem as refused:
                status,response = refused.status,refused.response()
            except TimeoutError:
                status,response = 408,{'error':'REQUEST_TIMED_OUT'}
            except Exception:
                LOG.exception('error returning a decision')
                status,response = 500,{'error':'INTERNAL_ERROR'}
            payload = stable(response).encode()
            self.send_response(status)
            self.send_header('Content-Length',str(len(payload)))
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            self.wfile.write(payload)
    return Exchange


def server(desk,host,port):
    with ThreadingHTTPServer((host,port),request_handler(desk)) as http:
        print(stable({'listening':str(host),'port':http.server_port,'healthz':'/healthz'}),flush=True)
        http.serve_forever()
