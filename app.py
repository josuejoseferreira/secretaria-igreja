import os, re, glob, json, sys, secrets, hashlib, base64, unicodedata, time, subprocess, shutil, tempfile
from functools import wraps
import psycopg, psycopg.conninfo
import politica
from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from markupsafe import Markup, escape
from flask import Flask, request, jsonify, session, redirect, render_template, g, Response, has_request_context
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash as _scrypt_hash, check_password_hash as _scrypt_check
try:   # Argon2id (pip install argon2-cffi). Sem a biblioteca o sistema continua funcionando com scrypt (também memory-hard) até ela ser instalada.
    from argon2 import PasswordHasher
    _PH = PasswordHasher()
except ImportError: _PH = None

def generate_password_hash(senha):
    """Hash de senha: Argon2id quando disponível; senão scrypt. Nunca guarda a senha em claro."""
    return _PH.hash(senha) if _PH else _scrypt_hash(senha)

def check_password_hash(h, senha):
    try:
        if str(h).startswith("$argon2"): return bool(_PH) and bool(_PH.verify(h, senha))
        return _scrypt_check(h, senha)
    except Exception: return False

def precisa_rehash(h):
    """Hash antigo (scrypt) é regravado como Argon2id no próximo login bem-sucedido."""
    return bool(_PH) and not str(h).startswith("$argon2")

from flask.json.provider import DefaultJSONProvider
class Prov(DefaultJSONProvider):
    def default(self, o):
        return o.isoformat() if hasattr(o, "isoformat") else super().default(o)
app = Flask(__name__)
app.json = Prov(app)
BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE, ".env"), encoding="utf-8-sig")   # aceita o .env salvo com BOM pelo Bloco de Notas
def cfg(nome):
    v = os.environ.get(nome, "").strip()
    if not v: sys.exit(f"Configuração ausente: {nome}. Veja o .env.example e o README.")
    return v
DB = cfg("DATABASE_URL")
# Conta de SUPORTE TÉCNICO: única criada na instalação; pertence ao responsável técnico. As demais contas são da igreja.
LOGIN = cfg("SUPORTE_LOGIN").lower()
if LOGIN != "suporte": sys.exit("Configuração inválida: SUPORTE_LOGIN deve ser 'suporte'. Veja o .env.example e o README.")
NOME_SUPORTE = "Suporte técnico"
LOGINS_RESERVADOS = {"admin", "zack"}   # a igreja usa contas individuais: estes logins não são aceitos
app.secret_key = cfg("SECRET_KEY")
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", PERMANENT_SESSION_LIFETIME=28800,
                  SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1")
# Atrás do Render (um proxy): TRUST_PROXY=1 faz o sistema enxergar o IP real do visitante. Sem proxy, deixe desligado
# (ligar sem proxy deixaria o visitante forjar o próprio IP).
if os.environ.get("TRUST_PROXY") == "1": app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
INATIVIDADE = 15 * 60          # segundos sem uso até a sessão ser bloqueada (pede a senha de novo)
LOGIN_FALHAS_MAX = 5           # 5 senhas incorretas seguidas = conta bloqueada até o administrador liberar
IP_FALHAS_MAX, IP_JANELA = 5, "15 minutes"   # 5 falhas por origem (IP) em 15 min: recusa novas tentativas dessa origem (sem contá-las contra as contas)
MSG_LOGIN = "Não foi possível entrar. Confira o login e a senha ou procure a Secretaria."   # mesma resposta para qualquer falha
DUMMY_HASH = generate_password_hash(secrets.token_hex(16))   # equaliza o tempo de resposta quando o login não existe
N = ("nome", "Nome")
# slug: (nome, rótulo da data, campos comuns, campos por pessoa, chaves de nome, chave de exibição)
TIPOS = {
 "novo_convertido": ("Novo convertido", "Data da conversão", [], [N, ("contato1", "Contato 1"), ("contato2", "Contato 2"), ("email", "E-mail"), ("cep", "CEP"), ("logradouro", "Logradouro"), ("numero", "Número"), ("complemento", "Complemento"), ("bairro", "Bairro / Distrito"), ("cidade", "Cidade / Localidade"), ("uf", "UF")], ["nome"], "nome"),
 "batismo_aguas": ("Batismo nas águas", "Data do batismo", [("local", "Local")], [N], ["nome"], "nome"),
 "batismo_es": ("Batismo com Espírito Santo", "Data do batismo", [], [N], ["nome"], "nome"),
 "falecimento": ("Falecimento", "Data do falecimento", [], [N, ("motivo", "Motivo")], ["nome"], "nome"),
 "carta_saida": ("Carta de mudança – saída", "Data da carta", [], [N, ("destino", "Igreja de destino")], ["nome"], "nome"),
 "carta_entrada": ("Carta de mudança – entrada", "Data da carta", [], [N, ("origem", "Igreja de origem")], ["nome"], "nome"),
 "desligamento": ("Desligamento", "Data do desligamento", [], [N, ("obs", "Observação")], ["nome"], "nome"),
 "aclamacao": ("Aclamação", "Data da aclamação", [], [N, ("obs", "Observação")], ["nome"], "nome"),
 "cura_divina": ("Cura divina", "Data", [], [N, ("descricao", "Descrição")], ["nome"], "nome"),
 "crianca": ("Criança apresentada", "Data da apresentação", [], [("crianca", "Nome da criança"), ("mae", "Nome da mãe"), ("pai", "Nome do pai")], ["crianca", "mae", "pai"], "crianca"),
 "casamento": ("Casamento", "Data do casamento", [], [("noivo", "Nome do noivo"), ("noiva", "Nome da noiva")], ["noivo", "noiva"], "noivo"),
}

ENDER = {"cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf"}

def conn(direct=False):
    url = (os.environ.get("DATABASE_URL_DIRECT") or DB) if direct else DB
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=10)

def conta_suporte(c):
    return c.execute("SELECT id,login,perfil,ativo FROM usuarios WHERE login=%s", (LOGIN,)).fetchone()

def eh_login_suporte(login):
    return str(login).lower() == LOGIN

def nome_reservado(nome):
    """"Suporte técnico" identifica a conta de suporte na auditoria: nenhuma outra conta pode usar esse nome."""
    s = "".join(x for x in unicodedata.normalize("NFD", str(nome)) if not unicodedata.combining(x))
    return " ".join(s.split()).casefold() == "suporte tecnico"

def criar_conta_suporte(c):
    """Cria a conta de suporte se ela ainda não existir. Nunca altera uma conta existente."""
    if conta_suporte(c): return
    pw = cfg("SUPORTE_PASSWORD")
    if erro_senha(pw, LOGIN): sys.exit("SUPORTE_PASSWORD inválida: " + erro_senha(pw, LOGIN))
    uid = c.execute("INSERT INTO usuarios(nome,login,senha_hash,perfil) VALUES(%s,%s,%s,'admin') RETURNING id", (NOME_SUPORTE, LOGIN, generate_password_hash(pw))).fetchone()["id"]
    audit(c, "conta_suporte_criada", "usuarios", uid, depois=dict(login=LOGIN, perfil="admin"), motivo="Criação da conta de suporte técnico",
          usuario_id=None, usuario_nome="Procedimento técnico (servidor)", perfil="servidor")
    print(f"Conta de suporte técnico '{LOGIN}' criada.")

def init_db(confirmar_descarte_fotos=False):
    with conn(direct=True) as c:
        # vale só dentro desta transação; a migration 026 só descarta versões antigas de fotos se receber "sim"
        c.execute("SELECT set_config('app.confirmar_descarte_fotos', %s, true)", ("sim" if confirmar_descarte_fotos else "nao",))
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(arquivo text PRIMARY KEY)")
        done = {r["arquivo"] for r in c.execute("SELECT arquivo FROM schema_migrations")}
        for f in sorted(glob.glob(os.path.join(os.path.dirname(__file__), "migrations", "*.sql"))):
            n = os.path.basename(f)
            if n not in done:
                c.execute(open(f, encoding="utf-8").read())
                c.execute("INSERT INTO schema_migrations VALUES(%s)", (n,))
        for slug, t in TIPOS.items():
            c.execute("INSERT INTO tipos_ocorrencia(slug,nome) VALUES(%s,%s) ON CONFLICT(slug) DO UPDATE SET nome=EXCLUDED.nome", (slug, t[0]))
        criar_conta_suporte(c)

def erro_senha(s, login=None):
    """Regra de senha de todas as contas: 8 a 128 caracteres, com letras e números, e diferente do login."""
    if not isinstance(s, str) or not 8 <= len(s) <= 128: return "A senha deve ter entre 8 e 128 caracteres."
    if not (re.search(r"[A-Za-z]", s) and re.search(r"\d", s)): return "A senha deve ter letras e números."
    if login and s.lower() == str(login).lower(): return "A senha não pode ser igual ao login."
    if login == LOGIN and len(s) < 9: return "A senha da conta de suporte deve ter ao menos 9 caracteres."
    return None

def _ip():
    return (request.remote_addr or "")[:45] if has_request_context() else ""

_AUTO = object()
SEGREDOS = ("senha", "password", "token", "hash", "secret", "csrf")
def _limpa(x):
    """Remove qualquer campo de segredo antes de gravar na auditoria (a auditoria nunca guarda senha, hash ou token)."""
    if isinstance(x, dict): return {k: ("[omitido]" if any(t in str(k).lower() for t in SEGREDOS) else _limpa(v)) for k, v in x.items()}
    if isinstance(x, (list, tuple)): return [_limpa(i) for i in x]
    return x.isoformat() if hasattr(x, "isoformat") else x

def audit(c, operacao, entidade=None, registro_id=None, antes=None, depois=None, motivo=None, resultado="sucesso",
          usuario_id=_AUTO, usuario_nome=_AUTO, perfil=_AUTO):
    """Registro permanente de auditoria. Com `c` (a mesma conexão da operação) grava na MESMA transação: ou a operação e o
    registro valem juntos, ou nenhum dos dois. Sem `c`, abre a própria conexão."""
    rq = has_request_context()
    if usuario_id is _AUTO: usuario_id = session.get("uid") if rq else None
    if usuario_nome is _AUTO: usuario_nome = session.get("nome") if rq else None
    if perfil is _AUTO: perfil = getattr(g, "perfil", None) if rq else None
    if usuario_nome == NOME_SUPORTE: perfil = "suporte"
    args = (usuario_id, (usuario_nome or None), perfil, _ip() or None, operacao, entidade, None if registro_id is None else str(registro_id),
            None if antes is None else Jsonb(_limpa(antes)), None if depois is None else Jsonb(_limpa(depois)), motivo, resultado)
    sql = "INSERT INTO auditoria(usuario_id,usuario_nome,perfil,ip,operacao,entidade,registro_id,antes,depois,motivo,resultado) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    if c is not None: c.execute(sql, args)
    else:
        with conn() as c2: c2.execute(sql, args)

def _ip_limitado(c, ip):
    return c.execute("SELECT count(*) n FROM login_falhas_ip WHERE ip=%s AND created_at > now() - %s::interval", (ip, IP_JANELA)).fetchone()["n"] >= IP_FALHAS_MAX

def _falha_ip(c, ip):
    c.execute("INSERT INTO login_falhas_ip(ip) VALUES(%s)", (ip,))
    c.execute("DELETE FROM login_falhas_ip WHERE created_at < now() - interval '7 days'")   # tabela de controle (não é registro oficial): só a janela recente importa

def _falha_senha_conta(c, u, origem):
    """Conta uma senha incorreta. Na 5ª seguida a conta é BLOQUEADA, sem prazo: só o administrador libera.
    Retorna (tentativas, bloqueou_agora). Uma conta já bloqueada não é contada de novo.
    A conta de suporte nunca é bloqueada (terceiros não podem trancá-la); vale o limite por origem (IP)."""
    if u["login"] == LOGIN:
        audit(c, "login_falha", "usuarios", LOGIN, depois=dict(origem=origem), resultado="falha", usuario_id=u["id"], usuario_nome=u["nome"], perfil=u["perfil"])
        return 0, False
    r = c.execute("""UPDATE usuarios SET falhas_login=falhas_login+1,
        bloqueado=CASE WHEN falhas_login+1>=%(m)s THEN true ELSE bloqueado END,
        bloqueado_em=CASE WHEN falhas_login+1>=%(m)s THEN now() ELSE bloqueado_em END,
        bloqueio_motivo=CASE WHEN falhas_login+1>=%(m)s THEN %(mot)s ELSE bloqueio_motivo END,
        total_bloqueios=total_bloqueios+CASE WHEN falhas_login+1>=%(m)s THEN 1 ELSE 0 END
        WHERE id=%(id)s AND NOT bloqueado RETURNING falhas_login,bloqueado""",
        dict(m=LOGIN_FALHAS_MAX, mot=f"{LOGIN_FALHAS_MAX} tentativas de senha incorreta seguidas", id=u["id"])).fetchone()
    if not r: return LOGIN_FALHAS_MAX, False
    audit(c, "login_falha", "usuarios", u["login"], depois=dict(tentativa=r["falhas_login"], de=LOGIN_FALHAS_MAX, origem=origem),
          resultado="falha", usuario_id=u["id"], usuario_nome=u["nome"], perfil=u["perfil"])
    if r["bloqueado"]:
        audit(c, "conta_bloqueada", "usuarios", u["login"], depois=dict(tentativas=r["falhas_login"]), motivo="Quinta senha incorreta seguida",
              usuario_id=u["id"], usuario_nome=u["nome"], perfil=u["perfil"])
    return r["falhas_login"], bool(r["bloqueado"])

def csrf():
    if "csrf" not in session: session["csrf"] = secrets.token_hex(16)
    return session["csrf"]

def _sv(senha_hash):
    """Marca da senha atual: trocar a senha invalida as sessões abertas daquele usuário."""
    return hashlib.sha256(senha_hash.encode()).hexdigest()[:16]

def _nao_autenticado():
    return (jsonify(erro="Sessão expirada"), 401) if request.path.startswith("/api") else redirect("/login")

@app.before_request
def auth():
    if request.endpoint in ("health", "static", "privacidade"): return
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        tk = request.headers.get("X-CSRF-Token") or request.form.get("csrf") or ""
        if not tk or not secrets.compare_digest(tk, session.get("csrf", "")):
            return jsonify(erro="Token de segurança inválido. Recarregue a página."), 400
    if request.endpoint in ("login", "membro_entrada", "membro_sair"): return
    # A sessão do portal (senha única, "pm") e a do secretário/usuário ("uid") convivem no mesmo navegador sem se derrubar:
    # as telas do portal seguem a sessão do portal; o resto do sistema segue a do usuário. Por isso, atualizar a página
    # (F5) deixa cada aba onde estava.
    if "pm" in session and request.endpoint in PORTAL_ROTAS_CODIGO and _pm_manda(): return _auth_codigo()
    if "uid" not in session and "pm" in session: return _auth_codigo()   # membro que entrou pela senha única do portal
    if "uid" not in session: return _nao_autenticado()
    # Permissões vêm SEMPRE do banco (nunca do cookie): desativar, trocar o perfil ou as congregações
    # de alguém vale já na próxima requisição dele.
    congs, membro_ok = [], False
    with conn() as c:
        u = c.execute("SELECT id,nome,login,perfil,ativo,senha_hash,membro_id,trocar_senha,bloqueado FROM usuarios WHERE id=%s", (session["uid"],)).fetchone()
        if u and u["ativo"] and u["perfil"] == "membro":
            # conta de membro: o acesso precisa estar ATIVO e o cadastro vinculado não pode ter sido excluído (revogar vale na hora)
            membro_ok = bool(c.execute("SELECT 1 FROM membro_acesso a JOIN membros m ON m.id=a.membro_id WHERE a.usuario_id=%s AND a.membro_id=%s AND a.situacao='ativo' AND m.excluido_em IS NULL",
                                       (u["id"], u["membro_id"])).fetchone())
        elif u and u["ativo"] and u["perfil"] != "admin":
            congs = [r["congregacao_id"] for r in c.execute("SELECT congregacao_id FROM usuario_congregacoes WHERE usuario_id=%s", (u["id"],))]
    if not u or not u["ativo"] or u["bloqueado"] or session.get("sv") != _sv(u["senha_hash"]) or (u["perfil"] == "membro" and not membro_ok):
        session.clear(); return _nao_autenticado()
    if u["perfil"] == "membro" and not _portal_ativo():   # chave geral desligada: vale também para contas individuais já criadas
        session.clear(); return _portal_indisponivel()
    g.admin = u["perfil"] == "admin"
    g.congs = None if g.admin else congs   # None = todas; lista = somente essas congregações
    g.membro_id = u["membro_id"] if u["perfil"] == "membro" else None   # vem do BANCO, nunca do navegador
    g.trocar_senha = bool(u["trocar_senha"])
    g.login = u["login"]   # identificação na tela; lida do banco a cada requisição, então renomear vale na hora
    g.perfil = u["perfil"]
    session["nome"] = u["nome"]
    # Inatividade: 15 minutos sem uso bloqueiam a sessão; só a senha reabre. O servidor decide (o navegador só avisa).
    agora = time.time()
    if session.get("ult") is None: session["ult"] = agora
    if not session.get("travada") and agora - session["ult"] > INATIVIDADE:
        session["travada"] = True
        audit(None, "sessao_travada", "usuarios", u["id"], motivo="15 minutos sem uso")
    if session.get("travada"):
        if request.endpoint not in ("destravar", "logout"):
            if request.path.startswith("/api"): return jsonify(erro="Sessão bloqueada por inatividade. Informe a senha para continuar.", travada=True), 423
            return redirect("/destravar")
    elif request.headers.get("X-Atividade") != "automatica": session["ult"] = agora
    # Ciência da Política de Privacidade: exigida de todo usuário interno (inclusive suporte), ANTES da troca de senha.
    if not g.membro_id and request.endpoint not in ("confirmar_politica", "logout", "destravar"):
        with conn() as c:
            ciente = c.execute("SELECT 1 FROM aceite_politica WHERE usuario_id=%s AND versao=%s", (u["id"], politica.carregar()[0])).fetchone()
        if not ciente:
            if request.path.startswith("/api"): return jsonify(erro="Confirme a Política de Privacidade para continuar.", confirmar_politica=True), 403
            return redirect("/confirmar-politica")
    # Senha provisória (definida por um administrador): antes de usar o sistema, a pessoa cria a própria.
    if g.trocar_senha and not g.membro_id and request.endpoint not in ("minha_senha", "logout", "destravar"):
        if request.path.startswith("/api"): return jsonify(erro="Troque a senha provisória para continuar."), 403
        return redirect("/minha-senha")
    if g.membro_id:
        # Conta de membro: lista fechada (deny-by-default). Qualquer outra rota do sistema é negada no servidor.
        ep = request.endpoint
        if ep not in PORTAL_ROTAS: return _negado_membro()
        if g.trocar_senha and ep not in PORTAL_ROTAS_TROCA: return _negado_membro(trocar=True)

def _pm_manda():
    """Há sessão do portal (senha única). Nas telas do portal ela vale mesmo com um secretário/administrador logado no mesmo
    navegador; só cede lugar a uma conta individual de membro (perfil 'membro'), que tem o seu próprio fluxo."""
    if "uid" not in session: return True
    with conn() as c: u = c.execute("SELECT perfil FROM usuarios WHERE id=%s", (session["uid"],)).fetchone()
    return not u or u["perfil"] != "membro"

def _abrir_sessao_portal(pm):
    """Abre a sessão do portal SEM derrubar a do secretário aberta no mesmo navegador. Só uma conta individual de membro
    (que tem outro fluxo) sai da sessão ao entrar pela senha única."""
    uid = session.get("uid")
    if uid:
        with conn() as c: u = c.execute("SELECT perfil FROM usuarios WHERE id=%s", (uid,)).fetchone()
        if not u or u["perfil"] == "membro":
            for k in ("uid", "sv", "nome"): session.pop(k, None)
    session["pm"] = pm; session["pm_ult"] = time.time(); csrf()

PORTAL_INDISPONIVEL = "O acesso está temporariamente indisponível, fale com o secretário!"

def _portal_ativo():
    with conn() as c: return bool(c.execute("SELECT ativo FROM portal_config WHERE id=1").fetchone()["ativo"])

def _portal_indisponivel():
    if request.path.startswith("/api"): return jsonify(erro=PORTAL_INDISPONIVEL, portal_indisponivel=True), 401
    return redirect("/membro")

# Rotas que quem entrou pela SENHA ÚNICA pode usar (as mesmas telas do portal, sem troca de senha). Todo o resto é negado.
PORTAL_ROTAS_CODIGO = {"portal", "portal_ver", "portal_salvar", "portal_foto", "membro_sair"}

def _auth_codigo():
    """Sessão de membro aberta com a senha única. Tudo é conferido no BANCO a cada requisição: se o portal for desativado
    ou a senha trocada pelo administrador, a sessão cai na hora. O membro vem da sessão assinada, nunca do navegador."""
    pm = session.get("pm") or {}
    agora = time.time()
    if agora - session.get("pm_ult", agora) > INATIVIDADE:   # 15 min sem uso: a sessão por senha única termina
        session.pop("pm", None); session.pop("pm_ult", None)
        return (jsonify(erro="Sua sessão terminou por inatividade. Entre novamente.", sessao_expirada=True), 401) if request.path.startswith("/api") else redirect("/membro")
    if request.headers.get("X-Atividade") != "automatica": session["pm_ult"] = agora
    with conn() as c:
        cf = c.execute("SELECT ativo,versao FROM portal_config WHERE id=1").fetchone()
        ok = bool(cf["ativo"]) and cf["versao"] == pm.get("v") and (pm.get("m") is None or bool(
            c.execute("SELECT 1 FROM membros WHERE id=%s AND excluido_em IS NULL", (pm.get("m"),)).fetchone()))
        if ok and pm.get("t") == "envio":   # a Secretaria encerrou a liberação deste CPF?
            ok = bool(c.execute("SELECT 1 FROM portal_liberacoes WHERE id=%s AND encerrado_em IS NULL", (pm.get("r"),)).fetchone())
        elif ok and pm.get("t") == "alt":   # senha individual redefinida ou revogada?
            ok = bool(c.execute("SELECT 1 FROM portal_senhas WHERE membro_id=%s AND versao=%s AND senha_hash IS NOT NULL", (pm.get("m"), pm.get("r"))).fetchone())
        else: ok = False
    if not ok:
        off = not cf["ativo"]; session.pop("pm", None)   # só a sessão do portal cai; a do secretário (se houver) continua
        if off: return _portal_indisponivel()
        return (jsonify(erro="Seu acesso foi encerrado. Fale com o secretário.", sessao_expirada=True), 401) if request.path.startswith("/api") else redirect("/membro")
    g.perfil = "membro (senha única)"
    g.admin, g.congs, g.membro_id, g.trocar_senha, g.codigo, g.novo = False, [], pm.get("m"), False, True, pm.get("t") == "envio"   # novo = envio: formulário em branco, sem mostrar dados gravados
    g.cpf_liberado = pm.get("cpf")
    if request.endpoint not in PORTAL_ROTAS_CODIGO: return _negado_membro()

# Únicas rotas que uma conta de membro pode usar. Todo o resto do sistema responde 403/redireciona.
PORTAL_ROTAS = {"portal", "portal_ver", "portal_salvar", "portal_foto", "portal_senha", "logout", "destravar"}
PORTAL_ROTAS_TROCA = {"portal", "portal_senha", "logout", "destravar"}   # enquanto a senha inicial não for trocada

def _negado_membro(trocar=False):
    if request.path.startswith("/api"):
        return jsonify(erro="Troque a senha inicial para continuar." if trocar else "Acesso restrito.", trocar_senha=trocar), 403
    return redirect("/portal")

CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; connect-src 'self' https://viacep.com.br; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")

@app.after_request
def _cabecalhos(resp):
    # Cabeçalhos de segurança em todas as respostas. 'unsafe-inline' é necessário hoje porque as telas usam script e estilo
    # dentro do próprio HTML; fica como melhoria futura mover isso para arquivos (aí a CSP pode ficar estrita).
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if app.config["SESSION_COOKIE_SECURE"]: resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    # Dados pessoais e credenciais nunca ficam guardados no cache do navegador (a foto define o próprio cache privado).
    if request.endpoint != "static" and "Cache-Control" not in resp.headers: resp.headers["Cache-Control"] = "no-store"
    return resp

def so_admin(f):
    """Bloqueia a rota para quem não é administrador (a checagem é feita aqui, no servidor)."""
    @wraps(f)
    def w(*a, **k):
        if not g.admin: return jsonify(erro="Acesso restrito ao administrador."), 403
        return f(*a, **k)
    return w

def cong_ok(cid):
    """True se o usuário logado pode acessar essa congregação."""
    return g.admin or (cid is not None and cid in g.congs)

def membro_visivel(cong_id, status_membresia):
    """Cadastro do portal (sem congregação e sem status da membresia) fica visível a todo usuário, até a secretaria completá-lo."""
    return cong_ok(cong_id) or (cong_id is None and status_membresia is None)

def filtro_cong(coluna, w, p):
    """Para usuário comum, acrescenta à consulta a restrição às congregações liberadas."""
    if not g.admin: w.append(f"{coluna} = ANY(%s::int[])"); p.append(list(g.congs))

@app.route("/login", methods=["GET", "POST"])
def login():
    msg, status = "", 200
    if request.method == "POST":
        login_ = (request.form.get("login") or "").strip()[:60]; senha = request.form.get("senha") or ""
        if eh_login_suporte(login_): login_ = LOGIN   # "Suporte" digitado no celular é a mesma conta
        ip = _ip(); ident = login_ if LOGIN_RE.fullmatch(login_) else "(formato inválido)"   # nunca grava texto livre (poderia ser uma senha digitada no lugar errado)
        ok = desligado = membro = False; u = None
        with conn() as c:
            if _ip_limitado(c, ip):   # origem com tentativas demais: recusa SEM contar contra a conta (evita bloquear terceiros em massa)
                audit(c, "login_limitado_ip", "usuarios", ident, resultado="negado", usuario_id=None, usuario_nome=None, perfil="anônimo")
                msg, status = MSG_LOGIN, 429
            else:
                u = c.execute("SELECT * FROM usuarios WHERE login=%s", (login_,)).fetchone()
                senha_ok = check_password_hash(u["senha_hash"] if u else DUMMY_HASH, senha) and bool(u)   # sempre confere um hash: mesmo tempo com ou sem login
                if not u:
                    _falha_ip(c, ip); audit(c, "login_falha", "usuarios", ident, resultado="falha", usuario_id=None, usuario_nome=None, perfil="anônimo")
                elif not u["ativo"]:
                    _falha_ip(c, ip); audit(c, "login_conta_desativada", "usuarios", u["login"], resultado="negado", usuario_id=u["id"], usuario_nome=u["nome"], perfil=u["perfil"])
                elif u["bloqueado"]:   # bloqueada: nem a senha certa entra; só o administrador libera
                    _falha_ip(c, ip); audit(c, "login_conta_bloqueada", "usuarios", u["login"], resultado="negado", usuario_id=u["id"], usuario_nome=u["nome"], perfil=u["perfil"])
                elif not senha_ok:
                    _falha_ip(c, ip); _falha_senha_conta(c, u, "login")
                else:
                    membro = u["perfil"] == "membro"; ok = True
                    if membro:
                        desligado = not bool(c.execute("SELECT ativo FROM portal_config WHERE id=1").fetchone()["ativo"])
                        if desligado: ok = False
                        else: ok = bool(c.execute("SELECT 1 FROM membro_acesso a JOIN membros m ON m.id=a.membro_id WHERE a.usuario_id=%s AND a.situacao='ativo' AND m.excluido_em IS NULL", (u["id"],)).fetchone())
                    if ok:
                        c.execute("UPDATE usuarios SET falhas_login=0 WHERE id=%s", (u["id"],))
                        if precisa_rehash(u["senha_hash"]):   # atualiza o algoritmo do hash sem o usuário perceber
                            u["senha_hash"] = generate_password_hash(senha); c.execute("UPDATE usuarios SET senha_hash=%s WHERE id=%s", (u["senha_hash"], u["id"]))
                        if membro: c.execute("UPDATE membro_acesso SET ultimo_acesso_em=now() WHERE usuario_id=%s", (u["id"],))
                        audit(c, "login_sucesso", "usuarios", u["login"], usuario_id=u["id"], usuario_nome=u["nome"], perfil=u["perfil"])
                    else:
                        audit(c, "login_negado", "usuarios", u["login"], motivo="Portal desligado" if desligado else "Acesso do membro não está ativo", resultado="negado",
                              usuario_id=u["id"], usuario_nome=u["nome"], perfil=u["perfil"])
                if not ok and not msg: msg = PORTAL_INDISPONIVEL if desligado else MSG_LOGIN
        if ok:
            pm = None if membro else session.get("pm")   # entrar como secretário não derruba o portal aberto em outra aba
            pmu = session.get("pm_ult")
            session.clear(); session.permanent = True; session.update(uid=u["id"], nome=u["nome"], sv=_sv(u["senha_hash"]), ult=time.time())
            if pm: session["pm"] = pm; session["pm_ult"] = pmu or time.time()
            return redirect("/portal" if membro else "/")
        if not msg: msg = MSG_LOGIN
    return render_template("login.html", csrf=csrf(), msg=msg), status

@app.route("/destravar", methods=["GET", "POST"])
def destravar():
    """Sessão bloqueada por inatividade: só a senha da própria conta reabre. Errar a senha aqui conta na regra das 5 tentativas."""
    msg = ""
    if request.method == "POST":
        senha = request.form.get("senha") or ""; ip = _ip()
        with conn() as c:
            u = c.execute("SELECT id,nome,login,perfil,senha_hash,ativo,bloqueado FROM usuarios WHERE id=%s", (session["uid"],)).fetchone()
            if not u or not u["ativo"] or u["bloqueado"]:
                session.clear(); return redirect("/login")
            if _ip_limitado(c, ip): msg = MSG_LOGIN
            elif check_password_hash(u["senha_hash"], senha):
                c.execute("UPDATE usuarios SET falhas_login=0 WHERE id=%s", (u["id"],))
                session["travada"] = False; session["ult"] = time.time()
                audit(c, "sessao_destravada", "usuarios", u["login"])
                return redirect("/portal" if u["perfil"] == "membro" else "/")
            else:
                _falha_ip(c, ip); n, bloq = _falha_senha_conta(c, u, "destravar")
                if bloq: session.clear(); return redirect("/login")
                msg = "Senha incorreta."
    elif not session.get("travada"):
        session["travada"] = True; audit(None, "sessao_travada", "usuarios", session["uid"], motivo="Bloqueio manual/inatividade no navegador")
    with conn() as c: conta = c.execute("SELECT login FROM usuarios WHERE id=%s", (session["uid"],)).fetchone()   # identifica a conta para o gerenciador de senhas
    return render_template("login.html", csrf=csrf(), msg=msg, travada=True, login_usuario=conta["login"] if conta else "", nome=conta["login"] if conta else "", acao="/destravar"), (429 if msg == MSG_LOGIN else 200)

@app.route("/")
def index():
    return render_template("index.html", usuario=g.login, csrf=csrf(), admin=g.admin)

@app.get("/privacidade")
def privacidade():
    return render_template("privacidade.html", texto=politica.carregar()[2], confirmar=False)

@app.route("/confirmar-politica", methods=["GET", "POST"])
def confirmar_politica():
    if g.membro_id: return redirect("/portal")
    versao, sha, texto = politica.carregar()
    msg, st = "", 200
    if request.method == "POST":
        if request.form.get("ciente") != "sim": msg, st = "Marque a caixa de ciência para continuar.", 400
        elif request.form.get("versao") != versao: msg, st = "A política foi atualizada. Leia a nova versão.", 409
        else:
            with conn() as c:   # o usuário vem sempre da sessão, nunca do formulário
                if c.execute("INSERT INTO aceite_politica(usuario_id,versao,texto_sha256,confirmado) VALUES(%s,%s,%s,true) ON CONFLICT (usuario_id,versao) DO NOTHING RETURNING id",
                             (session["uid"], versao, sha)).fetchone():
                    audit(c, "politica_ciencia", "usuarios", session["uid"], depois=dict(versao=versao))
            return redirect("/")
    return render_template("privacidade.html", texto=texto, versao=versao, confirmar=True, csrf=csrf(), msg=msg), st

@app.route("/minha-senha", methods=["GET", "POST"])
def minha_senha():
    """Cada usuário troca a própria senha, informando a atual. Membros usam a tela do Portal."""
    msg, st = "", 200
    if request.method == "POST":
        atual, nova, conf = (request.form.get(k) or "" for k in ("atual", "nova", "confirma"))
        ip = _ip()
        with conn() as c:
            u = c.execute("SELECT id,nome,login,perfil,senha_hash FROM usuarios WHERE id=%s FOR UPDATE", (session["uid"],)).fetchone()
            if _ip_limitado(c, ip): msg, st = MSG_LOGIN, 429
            elif not check_password_hash(u["senha_hash"], atual):
                _falha_ip(c, ip); _falha_senha_conta(c, u, "troca de senha")
                msg, st = "Senha atual incorreta.", 400
            else:
                msg = erro_senha(nova, u["login"]) or ("A confirmação não confere." if nova != conf else "") or ("A nova senha deve ser diferente da atual." if nova == atual else "")
                if msg: st = 400
                else:
                    h = generate_password_hash(nova)
                    c.execute("UPDATE usuarios SET senha_hash=%s,trocar_senha=false,falhas_login=0,updated_at=now() WHERE id=%s", (h, u["id"]))
                    audit(c, "senha_propria_alterada", "usuarios", u["id"])
                    session["sv"] = _sv(h)   # esta sessão continua; as outras caem
                    return redirect("/")
    return render_template("senha.html", csrf=csrf(), msg=msg, obrigatoria=g.trocar_senha), st

@app.get("/logout")
def logout():
    if session.get("uid"): audit(None, "logout", "usuarios", session["uid"])
    pm = session.get("pm"); pmu = session.get("pm_ult"); session.clear()   # sair do sistema não derruba o portal do membro aberto em outra aba
    if pm: session["pm"] = pm; session["pm_ult"] = pmu or time.time()
    return redirect("/login")

@app.get("/health")
def health():
    try:
        with conn() as c: c.execute("SELECT 1")
        return jsonify(status="ok")
    except Exception: return jsonify(status="erro"), 503

@app.errorhandler(psycopg.OperationalError)
def _db(e): return jsonify(erro="Banco de dados indisponível."), 503

@app.errorhandler(psycopg.errors.UndefinedTable)
@app.errorhandler(psycopg.errors.UndefinedColumn)
@app.errorhandler(psycopg.errors.InvalidColumnReference)   # ON CONFLICT sem o índice único da migration pendente
def _desatualizado(e):
    app.logger.exception("Banco desatualizado")
    return jsonify(erro='O banco de dados está desatualizado. Rode "python app.py migrate" (apontando para esse banco) e reinicie o app.'), 500

@app.errorhandler(Exception)
def _err(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException): return e
    app.logger.exception("Erro não tratado")
    return jsonify(erro="Erro interno. Tente novamente."), 500

@app.get("/api/meta")
def meta():
    w, p = [], []; filtro_cong("id", w, p); ex = (" AND " + w[0]) if w else ""; wt = (" WHERE " + w[0]) if w else ""
    with conn() as c:
        cg = c.execute("SELECT id,nome FROM congregacoes WHERE ativo" + ex + " ORDER BY nome", p).fetchall()
        todas = c.execute("SELECT id,nome,ativo FROM congregacoes" + wt + " ORDER BY nome", p).fetchall()
    tipos = [dict(slug=s, nome=t[0], data=t[1], comuns=[dict(k=k, l=l) for k, l in t[2]], campos=[dict(k=k, l=l, g=k in ENDER) for k, l in t[3]]) for s, t in TIPOS.items()]
    return jsonify(tipos=tipos, congregacoes=cg, todas=todas, membros=MEMBROS_META, usuario=dict(id=session["uid"], nome=session["nome"], perfil="admin" if g.admin else "usuario"))

@app.get("/api/painel")
def painel():
    w1, p1, w2, p2 = [], [], [], []; filtro_cong("l.congregacao_id", w1, p1); filtro_cong("id", w2, p2)
    with conn() as c:
        r = c.execute("""SELECT
          (SELECT count(*) FROM ocorrencias o JOIN lotes_ocorrencias l ON l.id=o.lote_id WHERE o.cancelado_em IS NULL AND l.situacao<>'Cancelada' AND date_trunc('month',l.data_ocorrencia)=date_trunc('month',current_date)""" + "".join(" AND " + x for x in w1) + """) mes,
          (SELECT count(*) FROM congregacoes WHERE ativo""" + "".join(" AND " + x for x in w2) + ") cong", p1 + p2).fetchone()
    return jsonify(r)

LISTA = """SELECT l.id,l.data_ocorrencia,t.nome tipo,t.slug tipo_slug,c.nome congregacao,l.situacao,u.nome responsavel,
  count(o.id) n, coalesce(array_agg(o.nome ORDER BY o.id) FILTER (WHERE o.id IS NOT NULL),'{}') nomes
  FROM lotes_ocorrencias l JOIN tipos_ocorrencia t ON t.id=l.tipo_ocorrencia_id JOIN congregacoes c ON c.id=l.congregacao_id
  JOIN usuarios u ON u.id=l.usuario_id LEFT JOIN ocorrencias o ON o.lote_id=l.id AND o.cancelado_em IS NULL"""

@app.get("/api/lotes")
def lotes():
    a, w, p = request.args, [], []
    filtro_cong("l.congregacao_id", w, p)
    if a.get("de"): w.append("l.data_ocorrencia>=%s"); p.append(a["de"])
    if a.get("ate"): w.append("l.data_ocorrencia<=%s"); p.append(a["ate"])
    if a.get("tipo"): w.append("t.slug=%s"); p.append(a["tipo"])
    if a.get("sit"): w.append("l.situacao=%s"); p.append(a["sit"])
    if a.get("cong"): w.append("l.congregacao_id=%s"); p.append(int(a["cong"]))
    if a.get("nome"):
        w.append("EXISTS(SELECT 1 FROM ocorrencias x WHERE x.lote_id=l.id AND x.cancelado_em IS NULL AND x.nome_busca LIKE '%%'||f_unaccent(%s)||'%%')"); p.append(a["nome"])
    sql = LISTA + (" WHERE " + " AND ".join(w) if w else "") + " GROUP BY l.id,t.nome,t.slug,c.nome,u.nome ORDER BY l.data_ocorrencia DESC,l.id DESC LIMIT 500"
    with conn() as c:
        return jsonify(c.execute(sql, p).fetchall())

@app.get("/api/registros")
def registros():
    a, w, p = request.args, ["o.cancelado_em IS NULL", "l.situacao<>'Cancelada'"], []
    filtro_cong("l.congregacao_id", w, p)
    if a.get("tipo"): w.append("t.slug=%s"); p.append(a["tipo"])
    if a.get("de"): w.append("l.data_ocorrencia>=%s"); p.append(a["de"])
    if a.get("ate"): w.append("l.data_ocorrencia<=%s"); p.append(a["ate"])
    if a.get("cong"): w.append("l.congregacao_id=%s"); p.append(int(a["cong"]))
    if a.get("nome"): w.append("o.nome_busca LIKE '%%'||f_unaccent(%s)||'%%'"); p.append(a["nome"])
    por = min(max(int(a.get("por") or 0), 0), 200); pag = max(int(a.get("pagina") or 1), 1)
    jn = "FROM ocorrencias o JOIN lotes_ocorrencias l ON l.id=o.lote_id JOIN tipos_ocorrencia t ON t.id=l.tipo_ocorrencia_id JOIN congregacoes c ON c.id=l.congregacao_id WHERE " + " AND ".join(w)
    with conn() as c:
        total = c.execute("SELECT count(*) n " + jn, p).fetchone()["n"]
        lim = f" LIMIT {por} OFFSET {(pag - 1) * por}" if por else " LIMIT 500"
        rows = c.execute("SELECT o.id,o.nome,t.nome tipo,t.slug tipo_slug,l.id lote,l.data_ocorrencia data,c.nome congregacao,l.situacao,l.dados_comuns comuns,o.dados_especificos d " + jn + " ORDER BY l.data_ocorrencia DESC,o.id DESC" + lim, p).fetchall()
    resp = jsonify(rows); resp.headers["X-Total-Count"] = str(total)
    return resp

@app.get("/api/ocorrencias/<int:id>")
def ver_oc(id):
    with conn() as c:
        o = c.execute("""SELECT o.id,t.slug tipo,l.data_ocorrencia data,l.congregacao_id,l.dados_comuns comuns,o.dados_especificos campos FROM ocorrencias o
          JOIN lotes_ocorrencias l ON l.id=o.lote_id JOIN tipos_ocorrencia t ON t.id=l.tipo_ocorrencia_id WHERE o.id=%s AND o.cancelado_em IS NULL""", (id,)).fetchone()
    return (jsonify(o), 200) if o and cong_ok(o["congregacao_id"]) else (jsonify(erro="Registro não encontrado."), 404)

@app.post("/api/ocorrencias")
def criar_oc():
    d = request.get_json() or {}
    d["linhas"] = [d.pop("campos", {})]
    return criar(d)

@app.put("/api/ocorrencias/<int:id>")
def editar_oc(id):
    d = request.get_json() or {}
    with conn() as c:
        o = c.execute("""SELECT o.id,o.lote_id,o.dados_especificos,t.slug tipo,l.congregacao_id,l.data_ocorrencia,l.dados_comuns FROM ocorrencias o
          JOIN lotes_ocorrencias l ON l.id=o.lote_id JOIN tipos_ocorrencia t ON t.id=l.tipo_ocorrencia_id WHERE o.id=%s AND o.cancelado_em IS NULL""", (id,)).fetchone()
        if not o or not cong_ok(o["congregacao_id"]): return jsonify(erro="Registro não encontrado."), 404
        d["linhas"] = [d.pop("campos", {})]
        ok, erros = validar(o["tipo"], d, o["congregacao_id"])
        if erros: return jsonify(erros=erros), 400
        comuns, regs = ok; v = regs[0]; lote = o["lote_id"]
        outros = c.execute("SELECT count(*) n FROM ocorrencias WHERE lote_id=%s AND cancelado_em IS NULL AND id<>%s", (lote, id)).fetchone()["n"]
        if outros:  # registro veio de um agrupamento antigo: separa para não alterar os demais
            lote = c.execute("INSERT INTO lotes_ocorrencias(tipo_ocorrencia_id,congregacao_id,data_ocorrencia,dados_comuns,usuario_id,situacao) SELECT tipo_ocorrencia_id,%s::int,%s::date,%s::jsonb,%s::int,situacao FROM lotes_ocorrencias WHERE id=%s RETURNING id",
                             (d["congregacao_id"], d["data"], Jsonb(comuns), session["uid"], o["lote_id"])).fetchone()["id"]
        else:
            c.execute("UPDATE lotes_ocorrencias SET data_ocorrencia=%s,congregacao_id=%s,dados_comuns=%s,updated_at=now() WHERE id=%s", (d["data"], d["congregacao_id"], Jsonb(comuns), lote))
        t = TIPOS[o["tipo"]]; nome = v[t[5]] if o["tipo"] != "casamento" else f"{v['noivo']} e {v['noiva']}"
        c.execute("UPDATE ocorrencias SET lote_id=%s,nome=%s,nome_busca=f_unaccent(%s),dados_especificos=%s,updated_at=now() WHERE id=%s", (lote, nome, " ".join(v[k] for k in t[4]), Jsonb(v), id))
        c.execute("INSERT INTO historico_ocorrencias(ocorrencia_id,lote_id,usuario_id,acao,dados_anteriores,dados_novos) VALUES(%s,%s,%s,'editada',%s,%s)",
                  (id, lote, session["uid"], Jsonb(dict(data=str(o["data_ocorrencia"]), congregacao_id=o["congregacao_id"], comuns=o["dados_comuns"], campos=o["dados_especificos"])),
                   Jsonb(dict(data=d["data"], congregacao_id=d["congregacao_id"], comuns=comuns, campos=v))))
    return jsonify(ok=True)

@app.delete("/api/ocorrencias/<int:id>")
def excluir_oc(id):
    with conn() as c:
        o = c.execute("SELECT o.lote_id,o.nome,o.dados_especificos,l.congregacao_id FROM ocorrencias o JOIN lotes_ocorrencias l ON l.id=o.lote_id WHERE o.id=%s AND o.cancelado_em IS NULL", (id,)).fetchone()
        if not o or not cong_ok(o["congregacao_id"]): return jsonify(erro="Registro não encontrado."), 404
        c.execute("UPDATE ocorrencias SET cancelado_em=now(),updated_at=now() WHERE id=%s", (id,))
        c.execute("INSERT INTO historico_ocorrencias(ocorrencia_id,lote_id,usuario_id,acao,dados_anteriores) VALUES(%s,%s,%s,'excluída',%s)", (id, o["lote_id"], session["uid"], Jsonb(o["dados_especificos"])))
        if not c.execute("SELECT 1 FROM ocorrencias WHERE lote_id=%s AND cancelado_em IS NULL", (o["lote_id"],)).fetchone():
            c.execute("UPDATE lotes_ocorrencias SET situacao='Cancelada',cancelado_em=now(),updated_at=now() WHERE id=%s", (o["lote_id"],))
    return jsonify(ok=True)

def validar(slug, d, manter=0):
    t = TIPOS.get(slug)
    if not t: return None, [dict(linha=0, msg="Tipo inválido.")]
    erros = []
    if not d.get("data"): erros.append(dict(linha=0, msg="Informe a data."))
    with conn() as c:
        cg = c.execute("SELECT 1 FROM congregacoes WHERE id=%s AND (ativo OR id=%s)", (d.get("congregacao_id") or 0, manter or 0)).fetchone()
    if not cg: erros.append(dict(linha=0, msg="Selecione uma congregação ativa."))
    elif not cong_ok(_int(d.get("congregacao_id"), None)): erros.append(dict(linha=0, msg="Você não tem acesso à congregação selecionada."))
    linhas = d.get("linhas") or []
    if not linhas: erros.append(dict(linha=0, msg="Adicione ao menos uma pessoa."))
    regs = []
    for i, l in enumerate(linhas, 1):
        v = {k: (l.get(k) or "").strip() for k, _ in t[3]}
        falta = [lb for k, lb in t[3] if k in t[4] and not v[k]]
        if falta: erros.append(dict(linha=i, msg="Preencha: " + ", ".join(falta)))
        if v.get("cep"):
            dig = re.sub(r"\D", "", v["cep"])
            if len(dig) == 8: v["cep"] = dig[:5] + "-" + dig[5:]
            else: erros.append(dict(linha=i, msg="CEP inválido (use 8 dígitos)."))
        if v.get("uf"):
            v["uf"] = v["uf"].upper()
            if not re.fullmatch(r"[A-Z]{2}", v["uf"]): erros.append(dict(linha=i, msg="UF inválida (2 letras)."))
        regs.append(v)
    comuns = {k: (d.get("comuns", {}).get(k) or "").strip() for k, _ in t[2]}
    return (comuns, regs), erros

def gravar_regs(c, lote_id, slug, regs, uid, acao):
    t = TIPOS[slug]
    for v in regs:
        nome = v[t[5]] if slug != "casamento" else f"{v['noivo']} e {v['noiva']}"
        busca = " ".join(v[k] for k in t[4])
        o = c.execute("INSERT INTO ocorrencias(lote_id,nome,nome_busca,dados_especificos) VALUES(%s,%s,f_unaccent(%s),%s) RETURNING id",
                      (lote_id, nome, busca, Jsonb(v))).fetchone()
        c.execute("INSERT INTO historico_ocorrencias(ocorrencia_id,lote_id,usuario_id,acao,dados_novos) VALUES(%s,%s,%s,%s,%s)", (o["id"], lote_id, uid, acao, Jsonb(v)))

@app.post("/api/lotes")
def criar(d=None):
    d = d or request.get_json(); slug = d.get("tipo")
    ok, erros = validar(slug, d)
    if erros: return jsonify(erros=erros), 400
    comuns, regs = ok
    with conn() as c:  # transação: commit no fim do bloco, rollback em exceção
        l = c.execute("INSERT INTO lotes_ocorrencias(tipo_ocorrencia_id,congregacao_id,data_ocorrencia,dados_comuns,usuario_id) VALUES((SELECT id FROM tipos_ocorrencia WHERE slug=%s),%s,%s,%s,%s) RETURNING id",
                      (slug, d["congregacao_id"], d["data"], Jsonb(comuns), session["uid"])).fetchone()
        c.execute("INSERT INTO historico_ocorrencias(lote_id,usuario_id,acao,dados_novos) VALUES(%s,%s,'lote criado',%s)", (l["id"], session["uid"], Jsonb(dict(d, linhas=len(regs)))))
        gravar_regs(c, l["id"], slug, regs, session["uid"], "criada")
    return jsonify(id=l["id"]), 201

def carregar(c, id):
    l = c.execute("""SELECT l.*,t.slug tipo,t.nome tipo_nome,cg.nome congregacao,u.nome responsavel FROM lotes_ocorrencias l
      JOIN tipos_ocorrencia t ON t.id=l.tipo_ocorrencia_id JOIN congregacoes cg ON cg.id=l.congregacao_id JOIN usuarios u ON u.id=l.usuario_id WHERE l.id=%s""", (id,)).fetchone()
    if l:
        l["linhas"] = [r["dados_especificos"] for r in c.execute("SELECT dados_especificos FROM ocorrencias WHERE lote_id=%s AND cancelado_em IS NULL ORDER BY id", (id,))]
        l["historico"] = c.execute("SELECT h.acao,h.created_at,u.nome usuario FROM historico_ocorrencias h JOIN usuarios u ON u.id=h.usuario_id WHERE h.lote_id=%s AND h.acao NOT IN ('criada','substituída') ORDER BY h.id", (id,)).fetchall()
    return l

@app.get("/api/lotes/<int:id>")
def ver(id):
    with conn() as c: l = carregar(c, id)
    return (jsonify(l), 200) if l and cong_ok(l["congregacao_id"]) else (jsonify(erro="Não encontrado"), 404)

@app.put("/api/lotes/<int:id>")
def editar(id):
    d = request.get_json()
    with conn() as c:
        l = carregar(c, id)
        if not l or not cong_ok(l["congregacao_id"]): return jsonify(erro="Não encontrado"), 404
        if l["situacao"] == "Cancelada": return jsonify(erros=[dict(linha=0, msg="Lotes cancelados não podem ser editados.")]), 400
        d["tipo"] = l["tipo"]
        ok, erros = validar(l["tipo"], d)
        if erros: return jsonify(erros=erros), 400
        comuns, regs = ok
        c.execute("INSERT INTO historico_ocorrencias(lote_id,usuario_id,acao,dados_anteriores,dados_novos) VALUES(%s,%s,'lote editado',%s,%s)",
                  (id, session["uid"], Jsonb(dict(data=str(l["data_ocorrencia"]), congregacao_id=l["congregacao_id"], comuns=l["dados_comuns"], linhas=l["linhas"])), Jsonb(d)))
        c.execute("UPDATE ocorrencias SET cancelado_em=now() WHERE lote_id=%s AND cancelado_em IS NULL", (id,))
        c.execute("UPDATE lotes_ocorrencias SET data_ocorrencia=%s,congregacao_id=%s,dados_comuns=%s,updated_at=now() WHERE id=%s", (d["data"], d["congregacao_id"], Jsonb(comuns), id))
        gravar_regs(c, id, l["tipo"], regs, session["uid"], "substituída")
    return jsonify(ok=True)

@app.post("/api/lotes/<int:id>/<acao>")
def mudar(id, acao):
    if acao != "cancelar": return jsonify(erro="Ação inválida"), 400
    with conn() as c:
        l = c.execute("SELECT situacao,congregacao_id FROM lotes_ocorrencias WHERE id=%s", (id,)).fetchone()
        if l and not cong_ok(l["congregacao_id"]): return jsonify(erro="Não encontrado"), 404
        if not l or l["situacao"] == "Cancelada":
            return jsonify(erro="Ação não permitida para a situação atual."), 400
        c.execute("UPDATE lotes_ocorrencias SET situacao='Cancelada',updated_at=now(),cancelado_em=now() WHERE id=%s", (id,))
        c.execute("INSERT INTO historico_ocorrencias(lote_id,usuario_id,acao,dados_anteriores,dados_novos) VALUES(%s,%s,%s,%s,%s)",
                  (id, session["uid"], "lote cancelada", Jsonb(dict(situacao=l["situacao"])), Jsonb(dict(situacao="Cancelada"))))
    return jsonify(ok=True)

@app.post("/api/congregacoes")
@app.put("/api/congregacoes/<int:id>")
@so_admin
def congregacao(id=None):
    d = request.get_json(); nome = (d.get("nome") or "").strip()
    if not nome: return jsonify(erro="Informe o nome da congregação."), 400
    try:
        with conn() as c:
            if id: c.execute("UPDATE congregacoes SET nome=%s,codigo=%s,ativo=%s,updated_at=now() WHERE id=%s", (nome, d.get("codigo") or None, bool(d.get("ativo", True)), id))
            else: c.execute("INSERT INTO congregacoes(nome,codigo,ativo) VALUES(%s,%s,%s)", (nome, d.get("codigo") or None, bool(d.get("ativo", True))))
            audit(c, "congregacao_alterada" if id else "congregacao_criada", "congregacoes", id, depois=dict(nome=nome, codigo=d.get("codigo") or None, ativo=bool(d.get("ativo", True))))
    except psycopg.errors.UniqueViolation:
        return jsonify(erro="Já existe uma congregação com esse nome."), 400
    return jsonify(ok=True)

@app.delete("/api/congregacoes/<int:id>")
@so_admin
def excluir_congregacao(id):
    # Preservação documental: congregação não é apagada de forma definitiva (o banco também impede). Use Inativar.
    audit(None, "exclusao_congregacao_negada", "congregacoes", id, resultado="negado", motivo="Preservação documental: use Inativar")
    return jsonify(erro="Congregações não são apagadas definitivamente, para preservar os registros. Use Inativar."), 409

@app.get("/api/congregacoes")
def congregacoes():
    w, p = [], []; filtro_cong("id", w, p)
    with conn() as c: return jsonify(c.execute("SELECT id,nome,codigo,ativo FROM congregacoes" + (" WHERE " + w[0] if w else "") + " ORDER BY nome", p).fetchall())

# ===================== MEMBROS, HISTÓRICO E ANIVERSARIANTES =====================
from datetime import date, datetime
from itertools import groupby

STATUS_MEMBRO = ["Ativo", "Inativo", "Desligado", "Faleceu", "Disciplinado", "Congregado"]
STATUS_MEMBRESIA = ["Membro", "Congregado"]
CARGOS = ["Obreiro", "Diácono", "Presbítero", "Evangelista", "Pastor"]
SEXOS = ["Masculino", "Feminino"]
ESTADOS_CIVIS = ["Solteiro(a)", "Casado(a)", "Divorciado(a)", "Viúvo(a)", "União estável"]
FORMAS_RECEBIMENTO = ["Batismo", "Aclamação", "Carta de mudança", "Reconciliação"]  # só sugestões; o campo é livre
MEMBROS_META = dict(status=STATUS_MEMBRO, membresia=STATUS_MEMBRESIA, cargos=CARGOS, sexos=SEXOS, estados_civis=ESTADOS_CIVIS, formas=FORMAS_RECEBIMENTO)
# Quem não deve aparecer na lista de aniversariantes (não fazem mais parte do rol ativo). Ajuste aqui se desejar outra regra.
SEM_ANIVERSARIO = ("Faleceu", "Desligado")
MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]
ROT_DATAS = dict(data_nascimento="Data de nascimento", data_conversao="Data de conversão", data_batismo="Data de batismo", data_chegada="Data de chegada", data_recebimento="Data de recebimento", data_saida="Data de saída")
COLS_MEMBRO = ["nome", "data_nascimento", "sexo", "estado_civil", "cpf", "sem_cpf", "telefone", "email", "cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf",
               "congregacao_id", "data_conversao", "data_batismo", "data_recebimento", "forma_recebimento", "status", "status_membresia", "cargo",
               "data_chegada", "data_saida", "forma_saida", "nome_mae", "nome_pai", "observacoes"]

def _int(x, padrao=0):
    try: return int(x)
    except (TypeError, ValueError): return padrao

def parse_data(x):
    """'' / None -> None; data válida -> date; texto inválido -> False."""
    if not x: return None
    try: return date.fromisoformat(str(x)[:10])
    except ValueError: return False

def cpf_valido(d):
    if len(d) != 11 or d == d[0] * 11: return False
    for n in (9, 10):
        if (sum(int(d[i]) * (n + 1 - i) for i in range(n)) * 10 % 11) % 10 != int(d[n]): return False
    return True

def validar_membro(d):
    """Valida e normaliza a ficha. Retorna (valores, lista_de_erros)."""
    erros, v = [], {}
    campos = v["_campos"] = {}   # mensagem -> campo do formulário (a página usa para destacar o campo certo)
    def s(k):
        x = d.get(k)
        return x.strip() if isinstance(x, str) else ""
    def erro(k, msg):
        erros.append(msg); campos[msg] = k
    def obr(k, rot): erro(k, f"{rot}: campo obrigatório.")
    v["nome"] = " ".join(s("nome").split())
    if not v["nome"]: obr("nome", "Nome completo")
    elif len(v["nome"]) > 200: erros.append("Nome muito longo (máximo de 200 caracteres).")
    for k, rot in ROT_DATAS.items():
        dt = parse_data(s(k))
        if dt is False or (dt and dt.year < 1900): erros.append(f"{rot} inválida."); dt = None
        elif dt and k in ("data_nascimento", "data_chegada", "data_saida") and dt > date.today(): erros.append(f"A {ROT_DATAS[k][0].lower() + ROT_DATAS[k][1:]} não pode ser futura."); dt = None
        v[k] = dt
    if not s("data_nascimento"): obr("data_nascimento", "Data de nascimento")
    for k, lista, rot in (("sexo", SEXOS, "Sexo"), ("estado_civil", ESTADOS_CIVIS, "Estado civil")):
        v[k] = s(k) or None
        if not v[k]: obr(k, rot)
        elif v[k] not in lista: erros.append(f"{rot} inválido."); v[k] = None
    cpf = re.sub(r"\D", "", s("cpf")); v["cpf"] = None
    v["sem_cpf"] = d.get("sem_cpf") is True   # "Não possui CPF": o CPF deixa de ser obrigatório (e não pode vir preenchido)
    if v["sem_cpf"]:
        if s("cpf"): erro("cpf", "Desmarque “Não possui CPF” ou apague o CPF informado.")
    elif not cpf: obr("cpf", "CPF")
    elif not cpf_valido(cpf): erros.append("CPF inválido.")
    else: v["cpf"] = f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"
    v["telefone"] = s("telefone") or None
    if v["telefone"] and not 8 <= len(re.sub(r"\D", "", v["telefone"])) <= 13: erros.append("Telefone inválido."); v["telefone"] = None
    v["email"] = s("email").lower() or None
    if v["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v["email"]): erros.append("E-mail inválido."); v["email"] = None
    cep = re.sub(r"\D", "", s("cep")); v["cep"] = None  # mesma regra da aba Ocorrências
    if not s("cep"): obr("cep", "CEP")
    elif len(cep) != 8: erros.append("CEP inválido (use 8 dígitos).")
    else: v["cep"] = cep[:5] + "-" + cep[5:]
    v["uf"] = s("uf").upper() or None
    if not v["uf"]: obr("uf", "Estado (UF)")
    elif not re.fullmatch(r"[A-Z]{2}", v["uf"]): erros.append("UF inválida (2 letras)."); v["uf"] = None
    for k in ("logradouro", "numero", "complemento", "bairro", "cidade", "forma_recebimento", "forma_saida", "nome_mae", "nome_pai"):
        v[k] = " ".join(s(k).split()) or None
        if v[k] and len(v[k]) > 200: erros.append(f"Campo muito longo: {k.replace('_', ' ')}."); v[k] = None
    for k, rot in (("logradouro", "Rua / Logradouro"), ("complemento", "Complemento"), ("bairro", "Bairro"), ("cidade", "Cidade")):
        if not v[k] and not any(m.startswith(f"Campo muito longo: {k}") for m in erros): obr(k, rot)
    # Número: obrigatório, salvo "Sem número (S/N)" (gravado como 'S/N' no próprio campo, sem coluna nova)
    sn = d.get("sem_numero") is True or (v["numero"] or "").upper().replace(" ", "") in ("S/N", "SN", "S.N.")
    if sn:
        if v["numero"] and v["numero"].upper().replace(" ", "") not in ("S/N", "SN", "S.N."): erro("numero", "Desmarque “Sem número (S/N)” ou apague o número informado.")
        else: v["numero"] = "S/N"
    elif not v["numero"] and not any(m.startswith("Campo muito longo: numero") for m in erros): obr("numero", "Número")
    v["observacoes"] = s("observacoes") or None
    if v["observacoes"] and len(v["observacoes"]) > 2000: erros.append("Campo muito longo: observacoes."); v["observacoes"] = None
    cg = d.get("congregacao_id"); v["congregacao_id"] = None
    if cg in (None, ""): obr("congregacao_id", "Congregação")
    else:
        v["congregacao_id"] = _int(cg, None)
        if v["congregacao_id"] is None: erros.append("Congregação inválida.")
    v["status"] = s("status")
    if v["status"] not in STATUS_MEMBRO: erros.append("Selecione o Status."); v["status"] = None
    v["status_membresia"] = s("status_membresia")
    if v["status_membresia"] not in STATUS_MEMBRESIA: erro("status_membresia", "Selecione o Status da Membresia."); v["status_membresia"] = None
    cargo = s("cargo"); v["cargo"] = None
    if v["status_membresia"] == "Membro":  # congregado não tem cargo
        if cargo and cargo not in CARGOS: erros.append("Cargo eclesiástico inválido.")
        else: v["cargo"] = cargo or None
    che, rec, sai = v["data_chegada"], v["data_recebimento"], v["data_saida"]
    if che and rec and che > rec: erros.append("A data de chegada não pode ser posterior à data de recebimento.")
    if sai and any(r and sai < r for r in (che, rec)): erros.append("A data de saída não pode ser anterior à data de chegada ou de recebimento.")
    if (sai or v["forma_saida"]) and v["status"] not in ("Desligado", "Faleceu"):
        erros.append("Informe a data e a forma de saída apenas quando o Status for Desligado ou Faleceu."); v["data_saida"] = v["forma_saida"] = None
    return v, erros

FOTO_MAX = 2 * 1024 * 1024   # a página reduz a foto para ~100 KB; este é o teto aceito pelo servidor

def validar_foto(texto):
    """Foto enviada como data URL (data:image/jpeg;base64,...). Confere o conteúdo real (não só o nome/tipo
    informado) e o tamanho. Retorna (bytes, tipo, erro)."""
    m = re.fullmatch(r"data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=\s]+)", texto.strip()) if isinstance(texto, str) else None
    if not m: return None, None, "Foto inválida. Use uma imagem JPG, PNG ou WEBP."
    try: b = base64.b64decode(m.group(2), validate=False)
    except Exception: return None, None, "Foto inválida. Use uma imagem JPG, PNG ou WEBP."
    if not b: return None, None, "Foto inválida."
    if len(b) > FOTO_MAX: return None, None, "A foto é grande demais (máximo de 2 MB depois de ajustada)."
    real = ("image/jpeg" if b[:3] == b"\xff\xd8\xff" else "image/png" if b[:8] == b"\x89PNG\r\n\x1a\n"
            else "image/webp" if b[:4] == b"RIFF" and b[8:12] == b"WEBP" else None)
    if real != m.group(1): return None, None, "O arquivo enviado não é uma imagem JPG, PNG ou WEBP válida."
    return b, real, None

def gravar_foto(c, mid, dados, tipo):
    """Foto ATUAL do membro, direto no PostgreSQL (nada em disco, nada em serviço externo). Há no máximo UMA por membro:
    a anterior, se existir, é sobrescrita e descartada de vez. Devolve True se havia foto antes."""
    tinha = c.execute("SELECT 1 FROM membro_foto WHERE membro_id=%s FOR UPDATE", (mid,)).fetchone() is not None
    c.execute("INSERT INTO membro_foto(membro_id,imagem,tipo,tamanho) VALUES(%s,%s,%s,%s) ON CONFLICT(membro_id) DO UPDATE SET imagem=EXCLUDED.imagem,tipo=EXCLUDED.tipo,tamanho=EXCLUDED.tamanho,atualizado_em=now()",
              (mid, dados, tipo, len(dados)))
    return tinha

def apagar_foto(c, mid):
    """Remove a foto atual do membro definitivamente. Devolve True se havia foto."""
    return c.execute("DELETE FROM membro_foto WHERE membro_id=%s", (mid,)).rowcount > 0

def validar_historico(lista):
    """Registros NOVOS do histórico: (data, descrição). O secretário nunca vem do cliente."""
    if not isinstance(lista, list): return [], ["Histórico inválido."]
    erros, out = [], []
    for i, h in enumerate(lista, 1):
        if not isinstance(h, dict): erros.append(f"Histórico, registro {i}: dados inválidos."); continue
        dt = parse_data(h["data"].strip() if isinstance(h.get("data"), str) else "")
        desc = h["descricao"].strip() if isinstance(h.get("descricao"), str) else ""
        if not dt or dt.year < 1900: erros.append(f"Histórico, registro {i}: informe uma data válida.")
        if not desc: erros.append(f"Histórico, registro {i}: informe a descrição.")
        elif len(desc) > 5000: erros.append(f"Histórico, registro {i}: descrição muito longa (máximo de 5000 caracteres).")
        if dt and dt.year >= 1900 and desc and len(desc) <= 5000: out.append((dt, desc))
    return out, erros

# ---------- Número de identificação da igreja (Fase 1) ----------
# Número oficial do membro nas fichas físicas e históricas; NÃO é o id interno do banco. Texto (preserva zeros à esquerda),
# único em toda a igreja, só o Administrador atribui/edita e toda mudança vai para a auditoria.
NUMID_ROT = "Número de identificação da igreja"
NUMID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9./-]{0,19}")
NUMID_LOCK = 7210024   # chave do bloqueio de aviso (advisory lock) que serializa quem atribui números
NUMID_DIGITOS = 4      # padrão da carteirinha: 0001, 0120, 1000

def normalizar_numid(x):
    """Texto digitado -> (valor, erro). Remove espaços das pontas. Número só com dígitos e menor que 4 posições completa com zeros à
    esquerda ('121' -> '0121'); valores maiores, com letras ou símbolos (fichas antigas, ex.: 'A-12/B') ficam exatamente como digitados."""
    if x is None: return None, None
    if not isinstance(x, str): return None, f"{NUMID_ROT}: valor inválido."
    t = x.strip()
    if not t: return None, None
    if not NUMID_RE.fullmatch(t): return None, f"{NUMID_ROT}: use de 1 a 20 caracteres (letras, números, ponto, barra ou hífen), sem espaços."
    if t.isdigit():
        if int(t) == 0: return None, f"{NUMID_ROT}: o número deve ser maior que zero (a sequência começa em 0001)."
        t = t.zfill(NUMID_DIGITOS)
    return t, None

def calcular_proximo_numid(maior):
    """Próximo da sequência a partir do MAIOR número puramente numérico já usado ('0120' -> '0121'). Sem nenhum número, começa em '0001'.
    Sempre com pelo menos 4 dígitos (zeros à esquerda); passa de 9999 apenas se a igreja realmente chegar lá. Texto, nunca inteiro."""
    return str(1 if maior is None else int(maior) + 1).zfill(NUMID_DIGITOS)

def proximo_numid(c):
    """Maior número numérico já usado na igreja (atribuído à mão ou não, inclusive de cadastros excluídos) + 1; '0001' se ainda não há nenhum.
    Só leitura: nunca renumera nem altera cadastros existentes. None apenas se o próximo estourar o limite de 20 caracteres."""
    r = c.execute("""SELECT numero_identificacao n FROM membros WHERE numero_identificacao ~ '^[0-9]+$'
                     ORDER BY length(ltrim(numero_identificacao,'0')) DESC, ltrim(numero_identificacao,'0') DESC, length(numero_identificacao) DESC LIMIT 1""").fetchone()
    n = calcular_proximo_numid(r["n"] if r else None)
    return n if NUMID_RE.fullmatch(n) else None

def _erro_numid(msg, status=400):
    return jsonify(erros=[dict(msg=msg, campo="numero_identificacao")]), status

def resolver_numid(c, d, atual, novo):
    """Decide o número gravado neste salvamento. Retorna (valor, modo, resposta_de_erro).
    valor None = não mexer no número. modo = 'manual' ou 'automatica'. Chamar DENTRO da transação, antes de gravar o cadastro.
    Atribuir ou editar é só do Administrador (o servidor decide; o navegador só esconde o campo). Qualquer pedido de outro perfil é
    negado e registrado. Número já atribuído nunca é trocado sozinho nem apagado. A reserva é segura: o bloqueio de aviso
    serializa quem gera/grava números e o índice único é a barreira final."""
    atual = atual or {}
    atual_num = atual.get("numero_identificacao")
    auto = d.get("numero_auto") is True
    presente = "numero_identificacao" in d   # campo ausente = "não mexer"; só um valor enviado (mesmo vazio) conta como pedido
    val, er = normalizar_numid(d.get("numero_identificacao"))
    if not g.admin:
        pede = auto or (presente and (bool(er) or (val or "").upper() != (atual_num or "").upper()))
        if novo:
            audit(c, "membro_identificacao_negada", "membros", None, resultado="negado", motivo="Cadastro novo por usuário que não é administrador")
            return None, None, _erro_numid("O número de identificação é obrigatório em todo novo cadastro e só o Administrador pode atribuí-lo. Peça ao Administrador para cadastrar este membro.", 403)
        if pede:
            audit(c, "membro_identificacao_negada", "membros", atual.get("id"), resultado="negado", motivo="Tentativa de atribuir ou alterar o número sem ser administrador")
            return None, None, _erro_numid("Somente o Administrador pode atribuir ou alterar o número de identificação.", 403)
        return None, None, None
    if er: return None, None, _erro_numid(er)
    if not presente and not auto:
        return (None, None, _erro_numid(f"{NUMID_ROT}: campo obrigatório.")) if novo else (None, None, None)
    c.execute("SELECT pg_advisory_xact_lock(%s)", (NUMID_LOCK,))
    if auto:
        if atual_num: return None, None, _erro_numid("Este cadastro já tem número de identificação. Desmarque “Gerar próximo número automaticamente”: um número já atribuído nunca é trocado sozinho.")
        n = proximo_numid(c)
        if not n: return None, None, _erro_numid("Não foi possível gerar o próximo número da sequência. Informe o número manualmente.", 409)
        return n, "automatica", None
    if val is None:
        if atual_num: return None, None, _erro_numid("O número de identificação já atribuído não pode ser apagado. Para corrigir, informe o novo número.")
        if novo: return None, None, _erro_numid(f"{NUMID_ROT}: campo obrigatório.")
        return None, None, None   # cadastro antigo sem número: regularização gradual, não bloqueia a edição dos demais dados
    if val == atual_num: return None, None, None
    # duplicidade: mesmo texto (sem diferenciar maiúsculas) OU mesmo valor numérico ('121' de uma ficha antiga == '0121'); inclui cadastros excluídos
    dup = c.execute("""SELECT id,nome FROM membros WHERE id IS DISTINCT FROM %s AND (upper(numero_identificacao)=upper(%s)
                       OR (%s ~ '^[0-9]+$' AND numero_identificacao ~ '^[0-9]+$' AND ltrim(numero_identificacao,'0')=ltrim(%s,'0'))) LIMIT 1""", (atual.get("id"), val, val, val)).fetchone()
    if dup: return None, None, _erro_numid(f"O número {val} já está atribuído a outro cadastro ({dup['nome']}). Não é permitido repetir números na igreja.", 409)
    return val, "manual", None

def auditar_numid(c, mid, antes, depois, modo):
    """Registro dedicado (valor anterior, novo valor, responsável e data saem da própria linha da auditoria)."""
    audit(c, "membro_identificacao_atribuida" if not antes else "membro_identificacao_alterada", "membros", mid,
          antes=dict(numero_identificacao=antes), depois=dict(numero_identificacao=depois, origem=modo))

MSG_NUMID_CONFLITO = "Este número acabou de ser atribuído a outro cadastro (gravação simultânea). Nada foi sobrescrito: tente novamente."

def conflito_unico(e):
    """UniqueViolation do índice do número de identificação? (o do CPF continua com a mensagem própria)"""
    return getattr(getattr(e, "diag", None), "constraint_name", "") == "ux_membros_numero_identificacao"

@app.get("/api/membros/identificacao/proximo")
@so_admin
def numid_proximo():
    """Mostra a sugestão do próximo número. NÃO reserva: a reserva acontece no salvamento, dentro da transação."""
    with conn() as c: n = proximo_numid(c)
    if not n: return jsonify(erro="Não foi possível sugerir o próximo número. Informe o número manualmente."), 409
    return jsonify(proximo=n)

# ---------- Carteirinhas (Fase 2) ----------
# Só o Administrador vê, seleciona e emite (decisão do projeto): TODAS as rotas abaixo usam @so_admin, checado no servidor.
# Lista = membros ATIVOS (status Ativo + status da membresia "Membro", a mesma definição do cartão "Membros ativos" da tela de Membros).
# "Com carteirinha" = o membro consta em pelo menos uma emissão. Emitir exige membro ativo E número de identificação atribuído.
CART_LOCK = 7210025           # bloqueio de aviso: serializa a geração (numeração do nome do arquivo sem repetir)
CART_MAX_LOTE = 500
CART_ATIVOS = "m.excluido_em IS NULL AND m.status='Ativo' AND m.status_membresia='Membro'"
CART_TEM = "EXISTS(SELECT 1 FROM carteirinha_emissoes e WHERE e.membro_id=m.id)"
CART_CARGO = "COALESCE(NULLIF(m.cargo,''),'Membro')"   # membro sem cargo eclesiástico aparece como "Membro" (como na especificação)

def _cart_filtro(a):
    w, p = [CART_ATIVOS], []
    if a.get("cong"): w.append("m.congregacao_id=%s"); p.append(_int(a["cong"]))
    if a.get("cargo") == "Membro": w.append("COALESCE(m.cargo,'')=''")
    elif a.get("cargo"): w.append("m.cargo=%s"); p.append(a["cargo"])
    if a.get("situacao") == "sem": w.append("NOT " + CART_TEM)
    elif a.get("situacao") == "com": w.append(CART_TEM)
    q = (a.get("nome") or "").strip()
    if q:
        w.append("(m.nome_busca LIKE '%%'||f_unaccent(%s)||'%%' OR upper(m.numero_identificacao) LIKE '%%'||upper(%s)||'%%')"); p += [q, q]
    return w, p

@app.get("/api/carteirinhas/resumo")
@so_admin
def cart_resumo():
    with conn() as c:
        r = c.execute("SELECT count(*) ativos, count(*) FILTER (WHERE " + CART_TEM + ") com FROM membros m WHERE " + CART_ATIVOS).fetchone()
    return jsonify(ativos=r["ativos"], com=r["com"], sem=r["ativos"] - r["com"])

@app.get("/api/carteirinhas")
@so_admin
def cart_lista():
    a = request.args; w, p = _cart_filtro(a)
    por = min(max(_int(a.get("por")), 0), 200) or 20; pag = max(_int(a.get("pagina"), 1), 1)
    jn = "FROM membros m LEFT JOIN congregacoes cg ON cg.id=m.congregacao_id WHERE " + " AND ".join(w)
    with conn() as c:
        total = c.execute("SELECT count(*) n " + jn, p).fetchone()["n"]
        rows = c.execute("SELECT m.id,m.numero_identificacao,m.nome,cg.nome congregacao," + CART_CARGO + " cargo," + CART_TEM + " tem_cartao " + jn
                         + f" ORDER BY m.nome_busca,m.id LIMIT {por} OFFSET {(pag - 1) * por}", p).fetchall()
    resp = jsonify(rows); resp.headers["X-Total-Count"] = str(total)
    return resp

@app.get("/api/carteirinhas/ids")
@so_admin
def cart_ids():
    """Ids selecionáveis (membro ativo COM número de identificação) dos filtros informados — para 'Selecionar todos sem cartão'.
    Quem está sem número não é selecionado (não pode receber carteirinha); a contagem volta para avisar a secretaria."""
    w, p = _cart_filtro(request.args)
    with conn() as c:
        rows = c.execute("SELECT m.id,m.numero_identificacao FROM membros m WHERE " + " AND ".join(w) + " ORDER BY m.nome_busca,m.id", p).fetchall()
    return jsonify(ids=[r["id"] for r in rows if r["numero_identificacao"]], sem_numero=sum(1 for r in rows if not r["numero_identificacao"]))

def _cart_foto(c, mid):
    """Foto do cadastro reduzida para o cartão (uma por vez: não carrega todas as fotos do lote na memória). None se não houver."""
    from carteirinha_pdf import foto_para_cartao
    r = c.execute("SELECT imagem FROM membro_foto WHERE membro_id=%s", (mid,)).fetchone()
    return foto_para_cartao(bytes(r["imagem"])) if r else None

@app.post("/api/carteirinhas/gerar")
@so_admin
def cart_gerar():
    d = request.get_json(silent=True) or {}
    ids = d.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        return jsonify(erro="Selecione ao menos um membro."), 400
    ids = sorted(set(ids))
    if len(ids) > CART_MAX_LOTE: return jsonify(erro=f"Selecione no máximo {CART_MAX_LOTE} membros por arquivo."), 400
    try:
        from carteirinha_pdf import montar_pdf
    except ImportError:
        return jsonify(erro="A biblioteca de PDF (reportlab) não está instalada no servidor. Rode: pip install -r requirements.txt"), 503
    with conn() as c:
        c.execute("SELECT pg_advisory_xact_lock(%s)", (CART_LOCK,))
        rows = c.execute("SELECT m.id,m.nome,m.numero_identificacao,m.status,m.status_membresia,m.excluido_em,m.nome_pai,m.nome_mae,m.data_nascimento,m.data_batismo,cg.nome congregacao," + CART_CARGO + " cargo," + CART_TEM + " tem "
                         "FROM membros m LEFT JOIN congregacoes cg ON cg.id=m.congregacao_id WHERE m.id = ANY(%s) ORDER BY m.nome_busca,m.id", (ids,)).fetchall()
        achados = {r["id"] for r in rows}; problemas = []
        if len(achados) != len(ids): problemas.append("há cadastro(s) selecionado(s) que não existem mais")
        for r in rows:
            if r["excluido_em"] or r["status"] != "Ativo" or r["status_membresia"] != "Membro": problemas.append(f"{r['nome']}: membro não está ativo")
            elif not r["numero_identificacao"]: problemas.append(f"{r['nome']}: sem número de identificação da igreja")
        if problemas:   # tudo ou nada: nenhum arquivo é gerado se alguém selecionado não pode receber carteirinha
            return jsonify(erro="Nenhuma carteirinha foi gerada. " + "; ".join(problemas[:5]) + ("; ..." if len(problemas) > 5 else "") + "."), 400
        tipos = ["segunda_via" if r["tem"] else "emissao" for r in rows]
        tipo = tipos[0] if len(set(tipos)) == 1 else "mista"
        ano = c.execute("SELECT to_char(now() AT TIME ZONE 'America/Sao_Paulo','YYYY') y").fetchone()["y"]
        seq = c.execute("SELECT COALESCE(max(substring(nome_arquivo from '_([0-9]+)[.]pdf$')::int),0)+1 n FROM carteirinha_arquivos WHERE nome_arquivo LIKE %s", (f"Carteirinhas\\_{ano}\\_%",)).fetchone()["n"]
        nome_arq = f"Carteirinhas_{ano}_{seq:03d}.pdf"
        pdf, paginas = montar_pdf(rows, lambda mid: _cart_foto(c, mid), titulo=nome_arq[:-4])
        uid, unome = session.get("uid"), session.get("nome") or "Administrador"
        arq = c.execute("INSERT INTO carteirinha_arquivos(nome_arquivo,pdf,tamanho,quantidade,paginas,tipo,usuario_id,usuario_nome) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,criado_em",
                        (nome_arq, pdf, len(pdf), len(rows), paginas, tipo, uid, unome)).fetchone()
        for r, tp in zip(rows, tipos):
            c.execute("INSERT INTO carteirinha_emissoes(arquivo_id,membro_id,tipo,numero_identificacao) VALUES(%s,%s,%s,%s)", (arq["id"], r["id"], tp, r["numero_identificacao"]))
        audit(c, "carteirinhas_geradas", "carteirinha_arquivos", arq["id"], depois=dict(arquivo=nome_arq, quantidade=len(rows), paginas=paginas, tipo=tipo, membros=[r["id"] for r in rows]))
    return jsonify(arquivo=dict(id=arq["id"], nome_arquivo=nome_arq, quantidade=len(rows), paginas=paginas, tipo=tipo, criado_em=arq["criado_em"].isoformat(), usuario_nome=unome)), 201

@app.get("/api/carteirinhas/arquivos")
@so_admin
def cart_arquivos():
    with conn() as c:
        rows = c.execute("SELECT id,nome_arquivo,criado_em,quantidade,paginas,tipo,usuario_nome FROM carteirinha_arquivos ORDER BY criado_em DESC,id DESC LIMIT 200").fetchall()
    return jsonify(rows)

@app.get("/api/carteirinhas/arquivos/<int:id>/pdf")
@so_admin
def cart_baixar(id):
    with conn() as c:
        r = c.execute("SELECT nome_arquivo,pdf,quantidade FROM carteirinha_arquivos WHERE id=%s", (id,)).fetchone()
        if not r: return jsonify(erro="Arquivo não encontrado."), 404
        audit(c, "carteirinha_arquivo_baixado", "carteirinha_arquivos", id, depois=dict(arquivo=r["nome_arquivo"], quantidade=r["quantidade"]))
    return Response(bytes(r["pdf"]), mimetype="application/pdf", headers={"Content-Disposition": f'attachment; filename="{r["nome_arquivo"]}"', "Cache-Control": "no-store"})

@app.get("/api/membros")
def membros():
    a, w, p = request.args, ["m.excluido_em IS NULL"], []
    if not g.admin:   # usuário comum: suas congregações + cadastros novos do portal ainda sem congregação/status
        w.append("(m.congregacao_id = ANY(%s::int[]) OR (m.congregacao_id IS NULL AND m.status_membresia IS NULL))"); p.append(list(g.congs))
    if a.get("status"): w.append("m.status=%s"); p.append(a["status"])
    if a.get("situacao") == "inativos": w.append("m.status <> 'Ativo' AND m.status_membresia IS NOT NULL")   # cartão Inativos: Membro/Congregado oficial cuja situação não é mais Ativo (cadastro sem status da membresia = ainda não oficial)
    if a.get("cong"): w.append("m.congregacao_id=%s"); p.append(_int(a["cong"]))
    if a.get("membresia") == "sem": w.append("m.status_membresia IS NULL")   # cadastros do portal aguardando a secretaria definir
    elif a.get("membresia"): w.append("m.status_membresia=%s"); p.append(a["membresia"])
    if a.get("cargo"): w.append("m.cargo=%s"); p.append(a["cargo"])
    if a.get("nome"):
        q = a["nome"].strip(); dig = re.sub(r"\D", "", q)
        if len(dig) >= 3 and re.fullmatch(r"[\d.\-\s]+", q):   # só números/pontuação: procura pelo CPF (com ou sem máscara)
            w.append("regexp_replace(coalesce(m.cpf,''), '[^0-9]', '', 'g') LIKE '%%'||%s||'%%'"); p.append(dig)
        else: w.append("m.nome_busca LIKE '%%'||f_unaccent(%s)||'%%'"); p.append(q)
    por = min(max(_int(a.get("por")), 0), 200); pag = max(_int(a.get("pagina"), 1), 1)
    jn = "FROM membros m LEFT JOIN congregacoes c ON c.id=m.congregacao_id WHERE " + " AND ".join(w)
    with conn() as c:
        total = c.execute("SELECT count(*) n " + jn, p).fetchone()["n"]
        lim = f" LIMIT {por} OFFSET {(pag - 1) * por}" if por else " LIMIT 500"
        rows = c.execute("SELECT m.id,m.status,c.nome congregacao,m.nome,m.status_membresia,m.cargo " + jn + " ORDER BY m.nome_busca,m.id" + lim, p).fetchall()
    resp = jsonify(rows); resp.headers["X-Total-Count"] = str(total)
    return resp

@app.get("/api/membros/<int:id>")
def ver_membro(id):
    with conn() as c:
        m = c.execute("SELECT m.*,cg.nome congregacao FROM membros m LEFT JOIN congregacoes cg ON cg.id=m.congregacao_id WHERE m.id=%s AND m.excluido_em IS NULL", (id,)).fetchone()
        if not m or not membro_visivel(m["congregacao_id"], m["status_membresia"]): return jsonify(erro="Membro não encontrado."), 404
        m["historico"] = c.execute("SELECT id,data,secretario_nome secretario,descricao FROM historico_membro WHERE membro_id=%s ORDER BY data,id", (id,)).fetchall()
        audit(c, "membro_consultado", "membros", id)   # consulta a dados pessoais/religiosos (sensíveis)
        f = c.execute("SELECT EXTRACT(EPOCH FROM atualizado_em)::bigint v FROM membro_foto WHERE membro_id=%s", (id,)).fetchone()
    m["tem_foto"], m["foto_v"] = bool(f), (f["v"] if f else None)
    m.pop("nome_busca", None)
    return jsonify(m)

@app.get("/api/membros/<int:id>/foto")
def foto_membro(id):
    with conn() as c:
        r = c.execute("SELECT f.imagem,f.tipo,m.congregacao_id,EXTRACT(EPOCH FROM f.atualizado_em)::bigint v FROM membro_foto f JOIN membros m ON m.id=f.membro_id WHERE f.membro_id=%s AND m.excluido_em IS NULL", (id,)).fetchone()
    if not r or not cong_ok(r["congregacao_id"]): return jsonify(erro="Foto não encontrada."), 404
    resp = Response(bytes(r["imagem"]), mimetype=r["tipo"])
    resp.headers["Cache-Control"] = "private, max-age=86400"   # o endereço leva ?v=<data da foto>, então trocar a foto renova
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Content-Disposition"] = "inline"
    resp.add_etag()
    return resp.make_conditional(request)

@app.post("/api/membros")
@app.put("/api/membros/<int:id>")
def salvar_membro(id=None):
    if (request.content_length or 0) > 4 * 1024 * 1024: return jsonify(erros=[dict(msg="Os dados enviados são grandes demais.")]), 413
    d = request.get_json(silent=True) or {}
    v, erros = validar_membro(d)
    novos, e2 = validar_historico(d.get("historico_novo") or [])
    erros += e2
    foto = None
    if d.get("foto"):  # foto nova ou substituta (a página manda a imagem já recortada e reduzida)
        foto = validar_foto(d["foto"])
        if foto[2]: erros.append(foto[2])
    if erros: return jsonify(erros=[dict(msg=m, campo=v["_campos"].get(m)) for m in erros]), 400
    try:
        with conn() as c:  # uma transação: ficha + novos registros do histórico, ou nada
            atual = None
            if id:
                atual = c.execute("SELECT * FROM membros WHERE id=%s AND excluido_em IS NULL FOR UPDATE", (id,)).fetchone()
                if not atual or not membro_visivel(atual["congregacao_id"], atual["status_membresia"]): return jsonify(erro="Membro não encontrado."), 404
            if not cong_ok(v["congregacao_id"]): return jsonify(erros=[dict(msg="Você não tem acesso à congregação selecionada.")]), 403
            if v["congregacao_id"] and not c.execute("SELECT 1 FROM congregacoes WHERE id=%s AND (ativo OR id=%s)", (v["congregacao_id"], (atual or {}).get("congregacao_id") or 0)).fetchone():
                return jsonify(erros=[dict(msg="Selecione uma congregação ativa.")]), 400
            num, modo_num, er_num = resolver_numid(c, d, atual if id else None, novo=not id)
            if er_num: return er_num
            vals = [v[k] for k in COLS_MEMBRO]
            if id:
                c.execute("UPDATE membros SET " + ",".join(k + "=%s" for k in COLS_MEMBRO) + ",nome_busca=f_unaccent(%s),updated_at=now() WHERE id=%s", vals + [v["nome"], id])
                if num is not None: c.execute("UPDATE membros SET numero_identificacao=%s WHERE id=%s", (num, id))
            else:
                id = c.execute("INSERT INTO membros(" + ",".join(COLS_MEMBRO) + ",numero_identificacao,nome_busca) VALUES(" + ",".join(["%s"] * (len(COLS_MEMBRO) + 1)) + ",f_unaccent(%s)) RETURNING id", vals + [num, v["nome"]]).fetchone()["id"]
                atual = False
            foto_aud = None   # o que vai para a auditoria: só o FATO (nunca o conteúdo da imagem anterior)
            if foto and not foto[2]:
                foto_aud = dict(antes="Com foto", depois="Foto substituída (a anterior foi descartada)") if gravar_foto(c, id, foto[0], foto[1]) else dict(antes=None, depois="Nova foto enviada")
            elif d.get("foto_remover") is True:
                if apagar_foto(c, id): foto_aud = dict(antes="Com foto", depois="Foto removida (descartada definitivamente)")
            for dt, desc in novos:  # secretário = usuário logado (nunca informado pelo navegador)
                c.execute("INSERT INTO historico_membro(membro_id,data,secretario_id,secretario_nome,descricao) VALUES(%s,%s,%s,%s,%s)", (id, dt, session["uid"], session["nome"], desc))
            ant = atual or {}   # valores anteriores x posteriores (CPF sempre mascarado) na auditoria
            dif = {k: dict(antes=_ver_valor(k, ant.get(k)), depois=_ver_valor(k, v[k])) for k in COLS_MEMBRO if _norm(ant.get(k)) != _norm(v[k])}
            if foto_aud: dif["foto"] = foto_aud
            if novos: dif["historico_novo"] = dict(antes=None, depois=f"{len(novos)} registro(s) acrescentado(s)")
            if num is not None: dif["numero_identificacao"] = dict(antes=ant.get("numero_identificacao"), depois=num)
            audit(c, "membro_alterado" if atual else "membro_criado", "membros", id, depois=dif)
            if num is not None: auditar_numid(c, id, ant.get("numero_identificacao"), num, modo_num)
    except psycopg.errors.UniqueViolation as e:
        if conflito_unico(e): return _erro_numid(MSG_NUMID_CONFLITO, 409)
        return jsonify(erros=[dict(msg="Já existe um membro cadastrado com este CPF.")]), 400
    return jsonify(id=id), (201 if atual is False else 200)

@app.delete("/api/membros/<int:id>")
def excluir_membro(id):
    w, p = ["id=%s", "excluido_em IS NULL"], [id]; filtro_cong("congregacao_id", w, p)
    with conn() as c:  # exclusão lógica: o cadastro sai das telas, o histórico permanece no banco
        n = c.execute("UPDATE membros SET excluido_em=now(),updated_at=now() WHERE " + " AND ".join(w), p).rowcount
        if n: audit(c, "membro_excluido_logico", "membros", id, motivo="Exclusão lógica: cadastro, histórico e documentos permanecem preservados")
    return (jsonify(ok=True), 200) if n else (jsonify(erro="Membro não encontrado."), 404)

def consultar_aniversariantes(a):
    """Filtra pelo dia/mês de nascimento (o ano é ignorado). Retorna (linhas, erro)."""
    de, ate = parse_data(a.get("de")), parse_data(a.get("ate"))
    if de is False or ate is False: return None, "Data inválida."
    mes = _int(a.get("mes"))
    if a.get("mes") and not 1 <= mes <= 12: return None, "Mês inválido."
    if de and ate and ate < de: return None, "O período final não pode ser anterior ao período inicial."
    w, p = ["m.excluido_em IS NULL", "m.data_nascimento IS NOT NULL", "m.status <> ALL(%s::text[])"], [list(SEM_ANIVERSARIO)]
    filtro_cong("m.congregacao_id", w, p)
    if a.get("cong"): w.append("m.congregacao_id=%s"); p.append(_int(a["cong"]))
    if a.get("nome"): w.append("m.nome_busca LIKE '%%'||f_unaccent(%s)||'%%'"); p.append(a["nome"])
    with conn() as c:
        rows = c.execute("SELECT m.id,m.nome,m.nome_busca,m.data_nascimento,cg.nome congregacao FROM membros m LEFT JOIN congregacoes cg ON cg.id=m.congregacao_id WHERE " + " AND ".join(w), p).fetchall()
    md = lambda x: x.month * 100 + x.day
    ini, fim = (md(de) if de else None), (md(ate) if ate else None)
    todo_ano = bool(de and ate and (ate - de).days >= 365)
    volta = bool(de and ate and not todo_ano and ini > fim)  # período que atravessa a virada do ano (ex.: 20/12 a 10/01)
    out = []
    for r in rows:
        n = r["data_nascimento"]; x = md(n)
        if mes and n.month != mes: continue
        if not todo_ano:
            if volta:
                if not (x >= ini or x <= fim): continue
            else:
                if ini is not None and x < ini: continue
                if fim is not None and x > fim: continue
        out.append(dict(id=r["id"], congregacao=r["congregacao"], nome=r["nome"], dia=n.day, mes=n.month, _md=x, _k=r["nome_busca"]))
    ref = ini if volta else 0
    out.sort(key=lambda r: (r["_md"] < ref, r["_md"], r["_k"]))  # dia (dentro do mês) e depois ordem alfabética
    for r in out: r.pop("_md"); r.pop("_k")
    return out, None

@app.get("/api/aniversariantes")
def api_aniversariantes():
    rows, erro = consultar_aniversariantes(request.args)
    if erro: return jsonify(erro=erro), 400
    return jsonify(rows=rows)

def texto_consulta(a):
    de, ate, mes = parse_data(a.get("de")), parse_data(a.get("ate")), _int(a.get("mes"))
    partes = []
    if mes: partes.append("Mês: " + MESES[mes - 1])
    if de and ate: partes.append(f"Período: {de:%d/%m} a {ate:%d/%m}")
    elif de: partes.append(f"Período: a partir de {de:%d/%m}")
    elif ate: partes.append(f"Período: até {ate:%d/%m}")
    return " | ".join(partes) or "Todos os meses"

@app.get("/aniversariantes/imprimir")
def imprimir_aniversariantes():
    a = request.args
    rows, erro = consultar_aniversariantes(a)
    if erro: return erro, 400
    cong = "Todas" if g.admin else "Todas as suas congregações"
    if a.get("cong"):
        with conn() as c: x = c.execute("SELECT nome FROM congregacoes WHERE id=%s", (_int(a["cong"]),)).fetchone()
        cong = x["nome"] if x and cong_ok(_int(a["cong"])) else "–"
    audit(None, "relatorio_impresso", "aniversariantes", None, depois=a.to_dict())
    grupos = [(MESES[k - 1] if len({r["mes"] for r in rows}) > 1 else None, list(g)) for k, g in groupby(rows, key=lambda r: r["mes"])]
    return render_template("aniversariantes_imprimir.html", grupos=grupos, total=len(rows), consulta=texto_consulta(a), congregacao=cong,
                           nome=(a.get("nome") or "").strip(), emitido=datetime.now().strftime("%d/%m/%Y %H:%M"), usuario=g.login)

# ===================== CONFIGURAÇÃO: FAIXAS ETÁRIAS E RESUMO DOS MEMBROS =====================
FAIXAS = [("crianca", "Crianças"), ("adolescente", "Adolescentes"), ("jovem", "Jovens"), ("adulto", "Adultos"), ("idoso", "Idosos")]
FAIXAS_PADRAO = dict(crianca=11, adolescente=17, jovem=29, adulto=59)  # idoso = acima de adulto (sem limite)
IDADE_MAX_FAIXA = 119

def carregar_limites(c):
    """Idade máxima de cada faixa (exceto a última). Usa o padrão se algum registro estiver ausente."""
    lim = {r["slug"]: r["idade_ate"] for r in c.execute("SELECT slug,idade_ate FROM faixas_etarias").fetchall()}
    return {k: (lim[k] if lim.get(k) is not None else FAIXAS_PADRAO[k]) for k in FAIXAS_PADRAO}

def faixas_descricao(lim):
    """Lista de faixas com intervalo [de, ate]; 'ate' é None na última (sem limite)."""
    out, de = [], 0
    for slug, nome in FAIXAS:
        ate = lim.get(slug)
        out.append(dict(slug=slug, nome=nome, de=de, ate=ate))
        if ate is not None: de = ate + 1
    return out

def validar_limites(d):
    erros, v = [], {}
    d = d if isinstance(d, dict) else {}
    for slug, nome in FAIXAS[:-1]:
        x = d.get(slug)
        x = str(x).strip() if x is not None and not isinstance(x, bool) else ""
        if not x: erros.append(dict(campo=slug, msg=f"Informe a idade limite de {nome}.")); continue
        if not re.fullmatch(r"\d{1,3}", x): erros.append(dict(campo=slug, msg=f"A idade limite de {nome} deve ser um número inteiro.")); continue
        if int(x) > IDADE_MAX_FAIXA: erros.append(dict(campo=slug, msg=f"A idade limite de {nome} deve estar entre 0 e {IDADE_MAX_FAIXA}.")); continue
        v[slug] = int(x)
    if not erros:
        ant = None
        for slug, nome in FAIXAS[:-1]:
            if ant and v[slug] <= v[ant[0]]: erros.append(dict(campo=slug, msg=f"A idade limite de {nome} deve ser maior que a de {ant[1]} ({v[ant[0]]})."))
            ant = (slug, nome)
    return v, erros

@app.get("/api/config/faixas-etarias")
def ver_faixas():
    with conn() as c: lim = carregar_limites(c)
    return jsonify(faixas=faixas_descricao(lim), padrao=FAIXAS_PADRAO)

@app.put("/api/config/faixas-etarias")
@so_admin
def salvar_faixas():
    v, erros = validar_limites(request.get_json(silent=True))
    if erros: return jsonify(erros=erros), 400
    with conn() as c:
        for i, (slug, nome) in enumerate(FAIXAS[:-1], 1):
            c.execute("INSERT INTO faixas_etarias(slug,nome,ordem,idade_ate) VALUES(%s,%s,%s,%s) ON CONFLICT(slug) DO UPDATE SET idade_ate=EXCLUDED.idade_ate,updated_at=now()", (slug, nome, i, v[slug]))
        lim = carregar_limites(c)
    return jsonify(faixas=faixas_descricao(lim), padrao=FAIXAS_PADRAO)

def idade_em(nasc, hoje):
    return hoje.year - nasc.year - ((hoje.month, hoje.day) < (nasc.month, nasc.day))

def resumo_membros(rows, lim, hoje):
    """Conta os cadastros ATIVOS por membresia, sexo e faixa etária (idade em anos completos)."""
    faixas = faixas_descricao(lim)
    r = dict(ativos=len(rows), membros=0, congregados=0, mulheres=0, homens=0, sem_sexo=0, sem_nascimento=0)
    cont = {f["slug"]: 0 for f in faixas}
    for x in rows:
        r["membros" if x["status_membresia"] == "Membro" else "congregados"] += 1
        if x["sexo"] == "Feminino": r["mulheres"] += 1
        elif x["sexo"] == "Masculino": r["homens"] += 1
        else: r["sem_sexo"] += 1
        if not x["data_nascimento"]: r["sem_nascimento"] += 1; continue
        idade = idade_em(x["data_nascimento"], hoje)
        for f in faixas:
            if f["ate"] is None or idade <= f["ate"]: cont[f["slug"]] += 1; break
    r["faixas"] = [dict(f, total=cont[f["slug"]]) for f in faixas]
    return r

@app.get("/api/painel/membros")
def painel_membros():
    with conn() as c:
        lim = carregar_limites(c)
        w, p = ["excluido_em IS NULL", "status='Ativo'"], []; filtro_cong("congregacao_id", w, p)
        rows = c.execute("SELECT sexo,status_membresia,data_nascimento FROM membros WHERE " + " AND ".join(w), p).fetchall()
    return jsonify(resumo_membros(rows, lim, date.today()))

# ===================== RELATÓRIO COMPARATIVO (período atual x anterior) =====================
import calendar
from datetime import timedelta

def ultimo_dia(d): return calendar.monthrange(d.year, d.month)[1]
def meses_atras(d, n):
    m = d.year * 12 + d.month - 1 - n
    return date(m // 12, m % 12 + 1, 1)

def periodo_anterior(de, ate):
    """Mesmo período, calculado para trás. Meses fechados (mês, trimestre, ano...) voltam o mesmo nº de meses;
    outros períodos voltam o mesmo nº de dias, terminando na véspera da data inicial."""
    if de.day == 1 and ate.day == ultimo_dia(ate):
        n = (ate.year - de.year) * 12 + ate.month - de.month + 1
        return meses_atras(de, n), de - timedelta(days=1)
    fim = de - timedelta(days=1)
    return fim - (ate - de), fim

def interpretar_descricao(d):
    """(tipo, chave, rótulo): 'ocorrencia' conta registros no período; 'estoque' conta pessoas na data final."""
    if d == "oc:todas": return "ocorrencia", None, "Todas as ocorrências"
    if d.startswith("oc:") and d[3:] in TIPOS: return "ocorrencia", d[3:], TIPOS[d[3:]][0]
    if d == "membros": return "estoque", ("membro", None), "Membros ativos"
    if d == "congregados": return "estoque", ("congregado", None), "Congregados ativos"
    if d == "geral": return "estoque", ("geral", None), "Geral: membros + congregados ativos"
    if d == "cargo:todos": return "estoque", ("membro", CARGO_TODOS), "Cargo eclesiástico: geral, todos os cargos juntos (membros ativos)"
    if d.startswith("cargo:") and d[6:] in CARGOS: return "estoque", ("membro", d[6:]), f"Cargo eclesiástico: {d[6:]} (membros ativos)"
    return None

def variacao(ant, atu):
    dif = atu - ant
    return dict(tipo="subiu" if dif > 0 else "caiu" if dif < 0 else "igual", dif=dif, pct=round(dif * 100 / ant) if ant else None)

def situacao_em(m, d):
    """'membro', 'congregado' ou None na data d (fim do dia), pelas datas da ficha:
    chegada (veio para a igreja) -> recebimento (registrado como membro) -> saída (carta, falecimento...)."""
    if m["data_saida"] and m["data_saida"] <= d: return None
    che, rec = m["data_chegada"], m["data_recebimento"]
    if m["status_membresia"] == "Membro":
        ini = rec or che
        if ini is None or ini <= d: return "membro"
        return "congregado" if che and che <= d else None
    ini = che or rec
    return "congregado" if ini is None or ini <= d else None

def contar_ocorrencias(rows, per_ant, per_atu):
    cont = {}
    for r in rows:
        c = cont.setdefault(r["congregacao_id"], [0, 0])
        if per_ant[0] <= r["data"] <= per_ant[1]: c[0] += r["n"]
        if per_atu[0] <= r["data"] <= per_atu[1]: c[1] += r["n"]
    return cont

CARGO_TODOS = "*"  # marcador: qualquer cargo eclesiástico (Obreiro, Diácono, Presbítero, Evangelista, Pastor)

def contar_estoque(membros, chave, per_ant, per_atu):
    quem, cargo = chave
    cont, sem_data = {}, 0
    for m in membros:
        if (m["data_chegada"] or m["data_recebimento"]) is None and not m["data_saida"]: sem_data += 1
        c = cont.setdefault(m["congregacao_id"], [0, 0])
        for i, d in enumerate((per_ant[1], per_atu[1])):
            sit = situacao_em(m, d)
            if quem == "geral": ok = sit is not None  # membros + congregados
            else: ok = sit == quem and (cargo is None or bool(m["cargo"]) if cargo == CARGO_TODOS else cargo is None or m["cargo"] == cargo)
            if ok: c[i] += 1
    return cont, sem_data

def parse_periodo(a):
    de, ate = parse_data(a.get("de")), parse_data(a.get("ate"))
    if not de or not ate:
        return None, None, ("Data inválida." if de is False or ate is False else "Informe a data inicial e a data final.")
    if ate < de: return None, None, "A data final não pode ser anterior à data inicial."
    return de, ate, None

def relatorio_comparativo(a):
    """Retorna (relatório, erro). Uma linha por congregação, com total e as notas de como o número foi calculado."""
    de, ate, erro = parse_periodo(a)
    if erro: return None, erro
    desc = interpretar_descricao(a.get("descricao") or "")
    if not desc: return None, "Descrição inválida."
    tipo, chave, rotulo = desc
    ant = periodo_anterior(de, ate); atu = (de, ate)
    notas = []
    with conn() as c:
        wc, pc = [], []; filtro_cong("id", wc, pc)
        congs = c.execute("SELECT id,nome,ativo FROM congregacoes" + (" WHERE " + wc[0] if wc else "") + " ORDER BY nome", pc).fetchall()
        if tipo == "ocorrencia":
            w, p = ["o.cancelado_em IS NULL", "l.situacao<>'Cancelada'", "l.data_ocorrencia BETWEEN %s AND %s"], [ant[0], ate]
            if chave: w.append("t.slug=%s"); p.append(chave)
            filtro_cong("l.congregacao_id", w, p)
            rows = c.execute("SELECT l.congregacao_id,l.data_ocorrencia data,count(*) n FROM ocorrencias o JOIN lotes_ocorrencias l ON l.id=o.lote_id "
                             "JOIN tipos_ocorrencia t ON t.id=l.tipo_ocorrencia_id WHERE " + " AND ".join(w) + " GROUP BY l.congregacao_id,l.data_ocorrencia", p).fetchall()
            cont = contar_ocorrencias(rows, ant, atu)
            notas.append("Conta os registros (pessoas) pela data da ocorrência, dentro de cada período. Ocorrências canceladas não entram.")
        else:
            wm, pm = ["excluido_em IS NULL"], []; filtro_cong("congregacao_id", wm, pm)
            membros = c.execute("SELECT congregacao_id,status_membresia,cargo,data_chegada,data_recebimento,data_saida FROM membros "
                                "WHERE " + " AND ".join(wm) + " AND (status='Ativo' OR data_saida IS NOT NULL)", pm).fetchall()
            cont, sem_data = contar_estoque(membros, chave, ant, atu)
            sem_saida = c.execute("SELECT count(*) n FROM membros WHERE " + " AND ".join(wm) + " AND status IN ('Desligado','Faleceu') AND data_saida IS NULL", pm).fetchone()["n"]
            notas.append(f"Posição no fim de cada período ({ant[1]:%d/%m/%Y} e {ate:%d/%m/%Y}), calculada pelas datas da ficha: chegada à igreja, recebimento (registro como membro) e saída (carta, falecimento ou desligamento).")
            if sem_data: notas.append(f"{sem_data} cadastro(s) sem data de chegada nem de recebimento foram considerados presentes em todos os períodos.")
            if sem_saida: notas.append(f"{sem_saida} cadastro(s) Desligado/Faleceu sem data de saída não entram na contagem; informe a data na ficha para que sejam considerados.")
            notas.append("A congregação" + (" e o cargo" if chave[1] else "") + " são os atuais do cadastro (o sistema não guarda o histórico de mudanças).")
    linhas = []
    for cg in congs:
        x = cont.get(cg["id"], [0, 0])
        if cg["ativo"] or x[0] or x[1]: linhas.append(dict(congregacao=cg["nome"], anterior=x[0], atual=x[1], variacao=variacao(*x)))
    x = cont.get(None, [0, 0])
    if x[0] or x[1]: linhas.append(dict(congregacao="Sem congregação", anterior=x[0], atual=x[1], variacao=variacao(*x)))
    ta, tb = sum(l["anterior"] for l in linhas), sum(l["atual"] for l in linhas)
    iso = lambda p: dict(de=p[0].isoformat(), ate=p[1].isoformat())
    return dict(descricao=rotulo, periodo_anterior=iso(ant), periodo_atual=iso(atu), linhas=linhas,
                total=dict(anterior=ta, atual=tb, variacao=variacao(ta, tb)), notas=notas), None

@app.get("/api/relatorios/comparativo")
def api_comparativo():
    r, erro = relatorio_comparativo(request.args)
    if erro: return jsonify(erro=erro), 400
    return jsonify(r)

@app.get("/relatorios/comparativo/imprimir")
def imprimir_comparativo():
    r, erro = relatorio_comparativo(request.args)
    if erro: return erro, 400
    audit(None, "relatorio_impresso", "comparativo", None, depois=request.args.to_dict())
    return render_template("relatorio_comparativo_imprimir.html", r=r, emitido=datetime.now().strftime("%d/%m/%Y %H:%M"), usuario=g.login)

# ===================== USUÁRIOS E PERMISSÕES (somente administrador) =====================
PERFIS = ("admin", "usuario")
LOGIN_RE = re.compile(r"^[A-Za-z0-9._-]{3,40}$")
@app.template_filter("quebra")
def quebra_login(t):
    """Permite quebrar um login longo depois de ponto, hífen ou sublinhado, sem cortar as partes."""
    return Markup(re.sub(r"([._-])", r"\1<wbr>", str(escape(t))))

MSG_LOGIN_EM_USO = "Este login já está em uso por outro usuário. Escolha outro."

class SemAdmin(Exception): pass

def validar_usuario(d, c, novo):
    """Valida os dados enviados pelo administrador. Retorna (valores, erros)."""
    erros, v = [], {}
    v["nome"] = (d.get("nome") or "").strip()
    if not v["nome"]: erros.append("Informe o nome do usuário.")
    elif len(v["nome"]) > 120: erros.append("Nome muito longo (máx. 120 caracteres).")
    if novo:
        v["login"] = (d.get("login") or "").strip()
        if not LOGIN_RE.fullmatch(v["login"]): erros.append("Login inválido: use de 3 a 40 letras, números, ponto, hífen ou sublinhado.")
    v["perfil"] = d.get("perfil")
    if v["perfil"] not in PERFIS: erros.append("Selecione o perfil de acesso."); v["perfil"] = None
    v["ativo"] = d.get("ativo") is not False and d.get("ativo") not in (0, "0", "false")
    senha = d.get("senha") or ""
    if senha or novo:
        er = erro_senha(senha, v.get("login"))
        if er: erros.append(er)
        else: v["senha"] = senha
    ids = d.get("congregacoes") or []
    if not isinstance(ids, list) or any(not isinstance(i, int) or isinstance(i, bool) for i in ids): erros.append("Lista de congregações inválida."); ids = []
    ids = sorted(set(ids))
    if ids:
        ok = {r["id"] for r in c.execute("SELECT id FROM congregacoes WHERE id = ANY(%s::int[])", (ids,))}
        if len(ok) != len(ids): erros.append("Há congregação inexistente na lista.")
    if v["perfil"] == "usuario" and not ids: erros.append("Selecione ao menos uma congregação para o usuário comum.")
    v["congregacoes"] = [] if v["perfil"] == "admin" else ids   # administrador acessa todas
    return v, erros

@app.get("/api/usuarios")
@so_admin
def listar_usuarios():
    with conn() as c:
        return jsonify(c.execute("""SELECT u.id,u.nome,u.login,u.perfil,u.ativo,u.bloqueado,u.falhas_login,u.bloqueado_em,u.desbloqueado_em,u.desbloqueado_por_nome,u.total_bloqueios,(u.login='suporte') suporte,
            coalesce(array_agg(uc.congregacao_id ORDER BY uc.congregacao_id) FILTER (WHERE uc.congregacao_id IS NOT NULL),'{}') congregacoes
            FROM usuarios u LEFT JOIN usuario_congregacoes uc ON uc.usuario_id=u.id WHERE u.perfil <> 'membro' GROUP BY u.id ORDER BY lower(u.nome),u.id""").fetchall())

def gravar_congs(c, uid, ids):
    c.execute("DELETE FROM usuario_congregacoes WHERE usuario_id=%s", (uid,))
    for i in ids: c.execute("INSERT INTO usuario_congregacoes(usuario_id,congregacao_id) VALUES(%s,%s)", (uid, i))

@app.post("/api/usuarios")
@so_admin
def criar_usuario():
    d = request.get_json(silent=True) or {}
    try:
        with conn() as c:
            v, erros = validar_usuario(d, c, True)
            if not eh_login_suporte(v.get("login")) and nome_reservado(v["nome"]): erros.append('O nome "Suporte técnico" é reservado à conta de suporte.')
            if str(v.get("login")).lower() in LOGINS_RESERVADOS: erros.append("Este login não é permitido. Use um login individual da pessoa.")
            if erros: return jsonify(erros=[dict(msg=m) for m in erros]), 400
            if eh_login_suporte(v["login"]):   # reservado: ninguém cria (nem duplica com outra grafia) a conta de suporte pela tela
                audit(c, "criacao_conta_tecnica_negada", "usuarios", v["login"], resultado="negado")
                msg = "Este login é reservado ao suporte técnico do sistema."
                return jsonify(erro=msg, erros=[dict(msg=msg)]), 403
            uid = c.execute("INSERT INTO usuarios(nome,login,senha_hash,perfil,ativo,trocar_senha) VALUES(%s,%s,%s,%s,%s,true) RETURNING id",
                            (v["nome"], v["login"], generate_password_hash(v["senha"]), v["perfil"], v["ativo"])).fetchone()["id"]
            gravar_congs(c, uid, v["congregacoes"])
            audit(c, "usuario_criado", "usuarios", uid, depois=dict(nome=v["nome"], login=v["login"], perfil=v["perfil"], ativo=v["ativo"], congregacoes=v["congregacoes"]))
    except psycopg.errors.UniqueViolation:
        return jsonify(erros=[dict(msg="Já existe um usuário com esse login.")]), 400
    return jsonify(id=uid), 201

@app.put("/api/usuarios/<int:id>")
@so_admin
def editar_usuario(id):
    d = request.get_json(silent=True) or {}
    try:
        with conn() as c:
            c.execute("SELECT id FROM usuarios WHERE perfil='admin' AND ativo FOR UPDATE")  # serializa mudanças de administradores
            alvo = c.execute("SELECT login FROM usuarios WHERE id=%s AND perfil <> 'membro' FOR UPDATE", (id,)).fetchone()
            if not alvo: return jsonify(erro="Usuário não encontrado."), 404
            if eh_login_suporte(alvo["login"]) and id != session["uid"]:   # conta de suporte técnico (SUPORTE_LOGIN): só o titular altera
                audit(c, "alteracao_conta_tecnica_negada", "usuarios", id, resultado="negado")
                msg = "Esta é a conta de suporte técnico do sistema. Somente o próprio titular pode alterá-la."
                return jsonify(erro=msg, erros=[dict(msg=msg)]), 403
            v, erros = validar_usuario(d, c, False)
            if id == session["uid"] and (v.get("perfil") != "admin" or not v["ativo"]):
                erros.append("Você não pode alterar o seu próprio perfil nem desativar a sua própria conta.")
            if eh_login_suporte(alvo["login"]) != nome_reservado(v["nome"]): erros.append('O nome "Suporte técnico" é exclusivo e fixo da conta de suporte.')
            if "senha" in v and id == session["uid"]: erros.append('Para a sua própria senha, use "Alterar minha senha".')
            antigo = alvo["login"]
            novo = str(d["login"] or "").strip() if "login" in d else antigo
            if novo != antigo:
                problema = None
                if eh_login_suporte(antigo): problema = "O login da conta de suporte é fixo e não pode ser alterado."
                elif not novo: problema = "Informe o login."
                elif not LOGIN_RE.fullmatch(novo): problema = "Login inválido: use de 3 a 40 letras, números, ponto, hífen ou sublinhado."
                elif eh_login_suporte(novo) or novo.lower() in LOGINS_RESERVADOS: problema = "Este login é reservado. Escolha outro."
                elif c.execute("SELECT 1 FROM usuarios WHERE lower(login)=lower(%s) AND id<>%s", (novo, id)).fetchone(): problema = MSG_LOGIN_EM_USO
                if problema:
                    erros.append(problema)
                    audit(c, "login_alterado", "usuarios", id, antes=dict(login=antigo), depois=dict(login=novo[:40]), motivo=problema, resultado="negado")
            if erros: return jsonify(erros=[dict(msg=m) for m in erros]), 400
            ant = c.execute("SELECT nome,perfil,ativo FROM usuarios WHERE id=%s", (id,)).fetchone()
            ant["congregacoes"] = [r["congregacao_id"] for r in c.execute("SELECT congregacao_id FROM usuario_congregacoes WHERE usuario_id=%s ORDER BY 1", (id,))]
            c.execute("UPDATE usuarios SET nome=%s,perfil=%s,ativo=%s,updated_at=now() WHERE id=%s", (v["nome"], v["perfil"], v["ativo"], id))
            if novo != antigo:
                c.execute("UPDATE usuarios SET login=%s WHERE id=%s", (novo, id))
                audit(c, "login_alterado", "usuarios", id, antes=dict(login=antigo), depois=dict(login=novo))
            if "senha" in v: c.execute("UPDATE usuarios SET senha_hash=%s,trocar_senha=true WHERE id=%s", (generate_password_hash(v["senha"]), id))   # senha provisória; trocar a senha NÃO desbloqueia a conta
            gravar_congs(c, id, v["congregacoes"])
            audit(c, "usuario_alterado", "usuarios", id, antes=ant, depois=dict(nome=v["nome"], perfil=v["perfil"], ativo=v["ativo"], congregacoes=v["congregacoes"], senha_alterada="senha" in v))
            if not c.execute("SELECT 1 FROM usuarios WHERE perfil='admin' AND ativo LIMIT 1").fetchone(): raise SemAdmin()
    except SemAdmin:
        return jsonify(erros=[dict(msg="O sistema precisa ter ao menos um administrador ativo.")]), 400
    except psycopg.errors.UniqueViolation:   # outro administrador gravou o mesmo login no mesmo instante
        return jsonify(erros=[dict(msg=MSG_LOGIN_EM_USO)]), 400
    return jsonify(ok=True)

@app.get("/api/usuarios/bloqueados")
@so_admin
def contas_bloqueadas():
    """Todas as contas bloqueadas (inclusive de membros) para o administrador desbloquear. Não é publicada para ninguém mais."""
    with conn() as c:
        return jsonify(c.execute("""SELECT id,nome,login,perfil,falhas_login,bloqueado_em,bloqueio_motivo,total_bloqueios,desbloqueado_em,desbloqueado_por_nome
                                    FROM usuarios WHERE bloqueado ORDER BY bloqueado_em DESC,id""").fetchall())

@app.post("/api/usuarios/<int:id>/desbloquear")
@so_admin
def desbloquear_usuario(id):
    """DESBLOQUEAR ACESSO: somente administrador ativo (conferido no servidor). Zera as tentativas; o histórico fica na auditoria."""
    d = request.get_json(silent=True) or {}
    motivo = (d.get("motivo") or "").strip()[:300] if isinstance(d.get("motivo"), str) else ""
    if id == session["uid"]: return jsonify(erro="Você não pode desbloquear a própria conta."), 403
    with conn() as c:
        r = c.execute("""UPDATE usuarios SET bloqueado=false,falhas_login=0,desbloqueado_em=now(),desbloqueado_por=%s,desbloqueado_por_nome=%s,updated_at=now()
                         WHERE id=%s AND bloqueado RETURNING login,nome,perfil,bloqueado_em,total_bloqueios""", (session["uid"], session["nome"], id)).fetchone()
        if not r: return jsonify(erro="Esta conta não está bloqueada."), 409
        audit(c, "desbloqueio_administrativo", "usuarios", id, antes=dict(bloqueado=True, bloqueado_em=r["bloqueado_em"]), depois=dict(bloqueado=False, login=r["login"], perfil=r["perfil"]), motivo=motivo or None)
    return jsonify(ok=True, login=r["login"])

# ---------------------------------------------------------------- LGPD: finalidades, direitos dos titulares, retenção, incidentes
# Tudo aqui é só do administrador. Nada é apagado: as decisões e andamentos ficam registrados (e na auditoria).
SOL_TIPOS = {"confirmacao": "Confirmação da existência de tratamento", "acesso": "Acesso aos dados", "correcao": "Correção de dados incompletos, inexatos ou desatualizados",
             "anonimizacao_bloqueio_eliminacao": "Anonimização, bloqueio ou eliminação de dados desnecessários, excessivos ou ilícitos", "portabilidade": "Portabilidade",
             "eliminacao_consentimento": "Eliminação de dados tratados com consentimento", "compartilhamento": "Informação sobre compartilhamento de dados",
             "nao_consentir": "Informação sobre a possibilidade de não consentir", "revogacao_consentimento": "Revogação do consentimento", "oposicao": "Oposição ao tratamento",
             "revisao_decisao": "Revisão de decisão automatizada", "outro": "Outra solicitação"}
INC_TIPOS = ("vazamento", "acesso_indevido", "perda_documentos", "roubo_credenciais", "alteracao_nao_autorizada", "exposicao_informacoes", "outro")

def _t(d, k, n=3000):
    v = d.get(k)
    return v.strip()[:n] if isinstance(v, str) and v.strip() else None

def _dias_uteis(inicio, n):
    """Soma n dias úteis (segunda a sexta). Feriados NÃO são considerados: confira o prazo real antes de comunicar."""
    d = inicio
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5: n -= 1
    return d

def _proto(c, prefixo, seq):
    return f"{prefixo}-{date.today().year}-{c.execute(f'SELECT nextval(%s::regclass) n', (seq,)).fetchone()['n']:05d}"

@app.get("/api/lgpd/config")
@so_admin
def lgpd_config_ler():
    with conn() as c: return jsonify(c.execute("SELECT controlador_nome,encarregado_nome,encarregado_contato,pequeno_porte,atualizado_em,atualizado_por_nome FROM lgpd_config WHERE id=1").fetchone())

@app.put("/api/lgpd/config")
@so_admin
def lgpd_config_salvar():
    d = request.get_json(silent=True) or {}
    with conn() as c:
        ant = c.execute("SELECT controlador_nome,encarregado_nome,encarregado_contato,pequeno_porte FROM lgpd_config WHERE id=1").fetchone()
        novo = dict(controlador_nome=_t(d, "controlador_nome", 200), encarregado_nome=_t(d, "encarregado_nome", 200), encarregado_contato=_t(d, "encarregado_contato", 200), pequeno_porte=bool(d.get("pequeno_porte")))
        c.execute("UPDATE lgpd_config SET controlador_nome=%(controlador_nome)s,encarregado_nome=%(encarregado_nome)s,encarregado_contato=%(encarregado_contato)s,pequeno_porte=%(pequeno_porte)s,atualizado_em=now(),atualizado_por_nome=%(por)s WHERE id=1", dict(novo, por=session["nome"]))
        audit(c, "lgpd_config_alterada", "lgpd_config", 1, antes=ant, depois=novo)
    return jsonify(ok=True)

@app.get("/api/lgpd/finalidades")
@so_admin
def lgpd_finalidades():
    with conn() as c: return jsonify(c.execute("SELECT * FROM lgpd_finalidades ORDER BY id").fetchall())

@app.put("/api/lgpd/finalidades/<int:id>")
@so_admin
def lgpd_finalidade_salvar(id):
    """Validar uma finalidade exige informar a base legal e a justificativa (o consentimento não é presumido)."""
    d = request.get_json(silent=True) or {}
    base, just, hip = _t(d, "base_legal", 500), _t(d, "justificativa", 3000), _t(d, "hipoteses_candidatas", 3000)
    validar = d.get("status") == "validada"
    if validar and not (base and just): return jsonify(erro="Para validar, informe a base legal escolhida e a justificativa de por que ela se aplica."), 400
    with conn() as c:
        ant = c.execute("SELECT base_legal,justificativa,status FROM lgpd_finalidades WHERE id=%s", (id,)).fetchone()
        if not ant: return jsonify(erro="Finalidade não encontrada."), 404
        c.execute("""UPDATE lgpd_finalidades SET base_legal=%s,justificativa=%s,hipoteses_candidatas=coalesce(%s,hipoteses_candidatas),status=%s,
                     validada_por_nome=CASE WHEN %s THEN %s ELSE NULL END,validada_em=CASE WHEN %s THEN now() ELSE NULL END,updated_at=now() WHERE id=%s""",
                  (base, just, hip, "validada" if validar else "proposta", validar, session["nome"], validar, id))
        audit(c, "lgpd_finalidade_validada" if validar else "lgpd_finalidade_alterada", "lgpd_finalidades", id, antes=ant, depois=dict(base_legal=base, justificativa=just, status="validada" if validar else "proposta"))
    return jsonify(ok=True)

@app.post("/api/lgpd/finalidades")
@so_admin
def lgpd_finalidade_criar():
    d = request.get_json(silent=True) or {}
    nome, desc, dados = _t(d, "nome", 200), _t(d, "descricao", 2000), _t(d, "dados_tratados", 2000)
    if not (nome and desc and dados): return jsonify(erro="Informe o nome, a descrição e os dados tratados."), 400
    try:
        with conn() as c:
            fid = c.execute("INSERT INTO lgpd_finalidades(nome,descricao,dados_tratados,sensivel,hipoteses_candidatas) VALUES(%s,%s,%s,%s,%s) RETURNING id", (nome, desc, dados, bool(d.get("sensivel")), _t(d, "hipoteses_candidatas"))).fetchone()["id"]
            audit(c, "lgpd_finalidade_criada", "lgpd_finalidades", fid, depois=dict(nome=nome))
    except psycopg.errors.UniqueViolation: return jsonify(erro="Já existe uma finalidade com esse nome."), 400
    return jsonify(id=fid), 201

@app.get("/api/lgpd/retencao")
@so_admin
def lgpd_retencao_listar():
    with conn() as c: return jsonify(c.execute("SELECT * FROM lgpd_retencao ORDER BY id").fetchall())

@app.put("/api/lgpd/retencao/<int:id>")
@so_admin
def lgpd_retencao_salvar(id):
    d = request.get_json(silent=True) or {}
    prazo, fund, acao = _t(d, "prazo_texto", 300), _t(d, "fundamento", 1000), d.get("acao_ao_fim")
    if acao not in ("revisar", "arquivar", "anonimizar", "bloquear", "eliminar_mediante_decisao"): return jsonify(erro="Ação ao fim do prazo inválida."), 400
    definida = d.get("status") == "definida"
    if definida and not (prazo and fund): return jsonify(erro="Para marcar como definida, informe o prazo e o fundamento (finalidade, obrigação legal ou outro motivo)."), 400
    rev = parse_data(d.get("proxima_revisao")) if d.get("proxima_revisao") else None
    with conn() as c:
        ant = c.execute("SELECT prazo_texto,fundamento,acao_ao_fim,status,proxima_revisao FROM lgpd_retencao WHERE id=%s", (id,)).fetchone()
        if not ant: return jsonify(erro="Categoria não encontrada."), 404
        c.execute("UPDATE lgpd_retencao SET prazo_texto=%s,fundamento=%s,acao_ao_fim=%s,status=%s,proxima_revisao=%s,observacoes=%s,atualizado_em=now(),atualizado_por_nome=%s WHERE id=%s",
                  (prazo, fund, acao, "definida" if definida else "a_definir", rev, _t(d, "observacoes", 2000), session["nome"], id))
        audit(c, "lgpd_retencao_alterada", "lgpd_retencao", id, antes=ant, depois=dict(prazo_texto=prazo, fundamento=fund, acao_ao_fim=acao, status="definida" if definida else "a_definir"))
    return jsonify(ok=True)

@app.get("/api/lgpd/solicitacoes")
@so_admin
def lgpd_sol_listar():
    sit = request.args.get("situacao")
    w, p_ = ("WHERE s.situacao=%s", (sit,)) if sit in ("recebida", "em_analise", "concluida") else ("", ())
    with conn() as c:
        return jsonify(c.execute(f"""SELECT s.id,s.protocolo,s.tipo,s.titular_nome,s.recebida_em,s.prazo_referencia,s.situacao,s.resultado,s.responsavel_nome,s.concluida_em,s.identidade_verificada,
                                     (s.situacao<>'concluida' AND s.prazo_referencia < current_date) atrasada FROM lgpd_solicitacoes s {w} ORDER BY s.id DESC LIMIT 300""", p_).fetchall())

@app.post("/api/lgpd/solicitacoes")
@so_admin
def lgpd_sol_criar():
    d = request.get_json(silent=True) or {}
    tipo, nome, desc = d.get("tipo"), _t(d, "titular_nome", 200), _t(d, "descricao", 3000)
    if tipo not in SOL_TIPOS: return jsonify(erro="Escolha o tipo da solicitação."), 400
    if not (nome and desc): return jsonify(erro="Informe o nome do titular e a descrição do pedido."), 400
    mid = _int(d.get("membro_id"), 0) or None
    rec = parse_data(d.get("recebida_em")) if d.get("recebida_em") else date.today()
    if rec is None: return jsonify(erro="Data de recebimento inválida."), 400
    with conn() as c:
        if mid and not c.execute("SELECT 1 FROM membros WHERE id=%s", (mid,)).fetchone(): return jsonify(erro="Cadastro de membro não encontrado."), 400
        proto = _proto(c, "SOL", "lgpd_solicitacoes_seq")
        sid = c.execute("""INSERT INTO lgpd_solicitacoes(protocolo,tipo,titular_nome,titular_contato,membro_id,descricao,canal,recebida_em,prazo_referencia,responsavel_id,responsavel_nome)
                           VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""", (proto, tipo, nome, _t(d, "titular_contato", 200), mid, desc, _t(d, "canal", 100), rec, rec + timedelta(days=15), session["uid"], session["nome"])).fetchone()["id"]
        c.execute("INSERT INTO lgpd_solicitacao_andamentos(solicitacao_id,acao,nota,por_nome) VALUES(%s,'registrada',%s,%s)", (sid, "Solicitação registrada", session["nome"]))
        audit(c, "lgpd_solicitacao_registrada", "lgpd_solicitacoes", sid, depois=dict(protocolo=proto, tipo=tipo, membro_id=mid))
    return jsonify(id=sid, protocolo=proto), 201

@app.get("/api/lgpd/solicitacoes/<int:id>")
@so_admin
def lgpd_sol_ver(id):
    with conn() as c:
        r = c.execute("SELECT * FROM lgpd_solicitacoes WHERE id=%s", (id,)).fetchone()
        if not r: return jsonify(erro="Solicitação não encontrada."), 404
        r["tipo_rotulo"] = SOL_TIPOS.get(r["tipo"], r["tipo"])
        r["andamentos"] = c.execute("SELECT acao,nota,por_nome,created_at FROM lgpd_solicitacao_andamentos WHERE solicitacao_id=%s ORDER BY id", (id,)).fetchall()
    return jsonify(r)

@app.post("/api/lgpd/solicitacoes/<int:id>/andamento")
@so_admin
def lgpd_sol_andamento(id):
    """Registra uma providência (ex.: identidade conferida, pedido de informação). Só acrescenta; nunca altera o que já foi registrado."""
    d = request.get_json(silent=True) or {}
    nota = _t(d, "nota", 2000)
    if not nota: return jsonify(erro="Descreva a providência."), 400
    with conn() as c:
        r = c.execute("SELECT situacao FROM lgpd_solicitacoes WHERE id=%s FOR UPDATE", (id,)).fetchone()
        if not r: return jsonify(erro="Solicitação não encontrada."), 404
        if r["situacao"] == "concluida": return jsonify(erro="Solicitação já concluída."), 409
        c.execute("INSERT INTO lgpd_solicitacao_andamentos(solicitacao_id,acao,nota,por_nome) VALUES(%s,%s,%s,%s)", (id, "providencia", nota, session["nome"]))
        c.execute("UPDATE lgpd_solicitacoes SET situacao='em_analise',identidade_verificada=identidade_verificada OR %s WHERE id=%s", (bool(d.get("identidade_verificada")), id))
        audit(c, "lgpd_solicitacao_andamento", "lgpd_solicitacoes", id, depois=dict(identidade_verificada=bool(d.get("identidade_verificada"))))
    return jsonify(ok=True)

@app.post("/api/lgpd/solicitacoes/<int:id>/concluir")
@so_admin
def lgpd_sol_concluir(id):
    """Decisão documentada. Não elimina nada automaticamente: eliminação/anonimização, quando cabíveis, são executadas por procedimento técnico autorizado e descritas em 'medida aplicada'."""
    d = request.get_json(silent=True) or {}
    res, fund, med = d.get("resultado"), _t(d, "fundamentacao", 3000), _t(d, "medida_aplicada", 2000)
    if res not in ("atendida", "atendida_parcialmente", "negada"): return jsonify(erro="Escolha o resultado."), 400
    if not fund: return jsonify(erro="Informe a fundamentação da decisão (inclusive a justificativa de conservação, se for o caso)."), 400
    with conn() as c:
        r = c.execute("""UPDATE lgpd_solicitacoes SET situacao='concluida',resultado=%s,decisao_fundamentacao=%s,medida_aplicada=%s,responsavel_id=%s,responsavel_nome=%s,concluida_em=now()
                         WHERE id=%s AND situacao<>'concluida' RETURNING protocolo""", (res, fund, med, session["uid"], session["nome"], id)).fetchone()
        if not r: return jsonify(erro="Solicitação não encontrada ou já concluída."), 409
        c.execute("INSERT INTO lgpd_solicitacao_andamentos(solicitacao_id,acao,nota,por_nome) VALUES(%s,'concluida',%s,%s)", (id, f"{res}: {fund}", session["nome"]))
        audit(c, "lgpd_solicitacao_concluida", "lgpd_solicitacoes", id, depois=dict(protocolo=r["protocolo"], resultado=res), motivo=fund)
    return jsonify(ok=True)

@app.get("/api/lgpd/solicitacoes/<int:id>/dados")
@so_admin
def lgpd_sol_dados(id):
    """Cópia dos dados do titular (acesso/portabilidade) em JSON. Só após conferir a identidade; a exportação fica na auditoria."""
    with conn() as c:
        r = c.execute("SELECT membro_id,protocolo,identidade_verificada FROM lgpd_solicitacoes WHERE id=%s", (id,)).fetchone()
        if not r or not r["membro_id"]: return jsonify(erro="Vincule a solicitação a um cadastro de membro para gerar a cópia dos dados."), 400
        if not r["identidade_verificada"]: return jsonify(erro="Registre primeiro a conferência da identidade do titular (providência com “identidade conferida”)."), 409
        m = c.execute("SELECT * FROM membros WHERE id=%s", (r["membro_id"],)).fetchone()
        out = dict(protocolo=r["protocolo"], gerado_em=datetime.now().isoformat(timespec="seconds"), cadastro={k: v for k, v in m.items() if k != "nome_busca"},
                   historico=c.execute("SELECT data,secretario_nome,descricao FROM historico_membro WHERE membro_id=%s ORDER BY data,id", (r["membro_id"],)).fetchall(),
                   alteracoes_pelo_portal=c.execute("SELECT usuario_nome,campos,created_at FROM membro_alteracoes WHERE membro_id=%s ORDER BY id", (r["membro_id"],)).fetchall(),
                   fichas_do_portal=c.execute("SELECT tipo,situacao,enviada_em,decidida_em,justificativa FROM portal_fichas WHERE membro_id=%s ORDER BY id", (r["membro_id"],)).fetchall())
        audit(c, "exportacao_dados_titular", "membros", r["membro_id"], depois=dict(protocolo=r["protocolo"]))
    resp = Response(json.dumps(out, ensure_ascii=False, indent=2, default=str), mimetype="application/json")
    resp.headers["Content-Disposition"] = f'attachment; filename="dados-titular-{r["protocolo"]}.json"'
    return resp

@app.get("/api/lgpd/incidentes")
@so_admin
def lgpd_inc_listar():
    with conn() as c:
        return jsonify(c.execute("""SELECT id,protocolo,tipo,conhecimento_em,situacao,risco_relevante,comunicar_anpd,anpd_comunicada_em,comunicar_titulares,titulares_comunicados_em,prazo_comunicacao,
                                    (situacao<>'encerrado' AND comunicar_anpd IS NOT FALSE AND anpd_comunicada_em IS NULL AND prazo_comunicacao < current_date) prazo_vencido
                                    FROM lgpd_incidentes ORDER BY id DESC LIMIT 300""").fetchall())

@app.post("/api/lgpd/incidentes")
@so_admin
def lgpd_inc_criar():
    d = request.get_json(silent=True) or {}
    tipo, desc = d.get("tipo"), _t(d, "descricao", 4000)
    if tipo not in INC_TIPOS: return jsonify(erro="Escolha o tipo do incidente."), 400
    if not desc: return jsonify(erro="Descreva o incidente."), 400
    conh = parse_data(d.get("conhecimento_em")) if d.get("conhecimento_em") else date.today()
    ocor = parse_data(d.get("ocorrido_em")) if d.get("ocorrido_em") else None
    if conh is None: return jsonify(erro="Data de ciência inválida."), 400
    with conn() as c:
        pp = c.execute("SELECT pequeno_porte FROM lgpd_config WHERE id=1").fetchone()["pequeno_porte"]
        prazo = _dias_uteis(conh, 6 if pp else 3)
        proto = _proto(c, "INC", "lgpd_incidentes_seq")
        iid = c.execute("""INSERT INTO lgpd_incidentes(protocolo,tipo,descricao,ocorrido_em,conhecimento_em,dados_afetados,titulares_afetados,medidas_adotadas,responsavel_nome,prazo_comunicacao,created_by_nome)
                           VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""", (proto, tipo, desc, ocor, conh, _t(d, "dados_afetados", 2000), _int(d.get("titulares_afetados"), 0) or None, _t(d, "medidas_adotadas", 3000),
                           _t(d, "responsavel_nome", 200) or session["nome"], prazo, session["nome"])).fetchone()["id"]
        c.execute("INSERT INTO lgpd_incidente_andamentos(incidente_id,acao,nota,por_nome) VALUES(%s,'registrado','Incidente registrado',%s)", (iid, session["nome"]))
        audit(c, "lgpd_incidente_registrado", "lgpd_incidentes", iid, depois=dict(protocolo=proto, tipo=tipo, prazo_comunicacao=prazo))
    return jsonify(id=iid, protocolo=proto, prazo_comunicacao=prazo.isoformat()), 201

@app.get("/api/lgpd/incidentes/<int:id>")
@so_admin
def lgpd_inc_ver(id):
    with conn() as c:
        r = c.execute("SELECT * FROM lgpd_incidentes WHERE id=%s", (id,)).fetchone()
        if not r: return jsonify(erro="Incidente não encontrado."), 404
        r["andamentos"] = c.execute("SELECT acao,nota,por_nome,created_at FROM lgpd_incidente_andamentos WHERE incidente_id=%s ORDER BY id", (id,)).fetchall()
    return jsonify(r)

@app.put("/api/lgpd/incidentes/<int:id>")
@so_admin
def lgpd_inc_salvar(id):
    """Avaliação do incidente: medidas, risco, e a decisão (fundamentada) de comunicar ou não à ANPD e aos titulares. Cada alteração vira andamento."""
    d = request.get_json(silent=True) or {}
    tri = lambda k: d.get(k) if isinstance(d.get(k), bool) else None
    risco, anpd, tit = tri("risco_relevante"), tri("comunicar_anpd"), tri("comunicar_titulares")
    just = _t(d, "justificativa_decisao", 3000)
    if (anpd is False or tit is False or risco is False) and not just: return jsonify(erro="Para decidir NÃO comunicar, registre a justificativa."), 400
    a_dt, t_dt = (parse_data(d.get("anpd_comunicada_em")) if d.get("anpd_comunicada_em") else None), (parse_data(d.get("titulares_comunicados_em")) if d.get("titulares_comunicados_em") else None)
    sit = d.get("situacao") if d.get("situacao") in ("aberto", "em_analise", "encerrado") else None
    with conn() as c:
        ant = c.execute("SELECT * FROM lgpd_incidentes WHERE id=%s FOR UPDATE", (id,)).fetchone()
        if not ant: return jsonify(erro="Incidente não encontrado."), 404
        if sit == "encerrado" and (ant["comunicar_anpd"] is None or ant["comunicar_titulares"] is None) and (anpd is None or tit is None):
            return jsonify(erro="Antes de encerrar, registre a decisão sobre comunicar (ou não) a ANPD e os titulares."), 400
        c.execute("""UPDATE lgpd_incidentes SET medidas_adotadas=coalesce(%s,medidas_adotadas),avaliacao_risco=coalesce(%s,avaliacao_risco),risco_relevante=coalesce(%s,risco_relevante),
                     comunicar_anpd=coalesce(%s,comunicar_anpd),comunicar_titulares=coalesce(%s,comunicar_titulares),justificativa_decisao=coalesce(%s,justificativa_decisao),
                     anpd_comunicada_em=coalesce(%s,anpd_comunicada_em),titulares_comunicados_em=coalesce(%s,titulares_comunicados_em),titulares_afetados=coalesce(%s,titulares_afetados),
                     dados_afetados=coalesce(%s,dados_afetados),situacao=coalesce(%s,situacao),updated_at=now() WHERE id=%s""",
                  (_t(d, "medidas_adotadas", 3000), _t(d, "avaliacao_risco", 3000), risco, anpd, tit, just, a_dt, t_dt, _int(d.get("titulares_afetados"), 0) or None, _t(d, "dados_afetados", 2000), sit, id))
        c.execute("INSERT INTO lgpd_incidente_andamentos(incidente_id,acao,nota,por_nome) VALUES(%s,'avaliacao',%s,%s)",
                  (id, _t(d, "nota", 2000) or "Avaliação/decisão atualizada", session["nome"]))
        audit(c, "lgpd_incidente_atualizado", "lgpd_incidentes", id, depois=dict(risco_relevante=risco, comunicar_anpd=anpd, comunicar_titulares=tit, situacao=sit), motivo=just)
    return jsonify(ok=True)

@app.post("/api/membros/<int:id>/retencao")
@so_admin
def membro_retencao(id):
    """Marcadores administrativos de conservação (arquivado, em revisão, bloqueio administrativo). Não apagam nada."""
    d = request.get_json(silent=True) or {}
    est, mot = d.get("estado"), _t(d, "motivo", 500)
    if est not in ("normal", "arquivado", "em_revisao", "bloqueado_administrativo"): return jsonify(erro="Estado inválido."), 400
    if est != "normal" and not mot: return jsonify(erro="Informe o motivo."), 400
    with conn() as c:
        ant = c.execute("SELECT retencao_estado FROM membros WHERE id=%s", (id,)).fetchone()
        if not ant: return jsonify(erro="Membro não encontrado."), 404
        c.execute("UPDATE membros SET retencao_estado=%s,retencao_motivo=%s,retencao_atualizado_em=now(),retencao_por_nome=%s WHERE id=%s", (est, mot, session["nome"], id))
        audit(c, "membro_retencao_alterada", "membros", id, antes=dict(estado=ant["retencao_estado"]), depois=dict(estado=est), motivo=mot)
    return jsonify(ok=True)

@app.get("/api/membros/excluidos")
@so_admin
def membros_excluidos():
    with conn() as c:
        return jsonify(c.execute("SELECT m.id,m.nome,m.excluido_em,g.nome congregacao FROM membros m LEFT JOIN congregacoes g ON g.id=m.congregacao_id WHERE m.excluido_em IS NOT NULL ORDER BY m.excluido_em DESC LIMIT 300").fetchall())

@app.post("/api/membros/<int:id>/restaurar")
@so_admin
def membro_restaurar(id):
    """Restauração autorizada de um cadastro excluído (a exclusão é lógica; nada foi apagado)."""
    try:
        with conn() as c:
            n = c.execute("UPDATE membros SET excluido_em=NULL,updated_at=now() WHERE id=%s AND excluido_em IS NOT NULL", (id,)).rowcount
            if not n: return jsonify(erro="Cadastro não encontrado ou não está excluído."), 404
            audit(c, "membro_restaurado", "membros", id, motivo=_t(request.get_json(silent=True) or {}, "motivo", 500))
    except psycopg.errors.UniqueViolation: return jsonify(erro="Há outro cadastro ativo com o mesmo CPF. Resolva isso antes de restaurar."), 409
    return jsonify(ok=True)

@app.get("/api/backups")
@so_admin
def backups_listar():
    """Registro das cópias de segurança, verificações e testes de restauração, com aviso se estão em dia."""
    with conn() as c:
        rows = c.execute("SELECT id,created_at,tipo,arquivo,tamanho_bytes,sha256,resultado,detalhes,executado_por FROM backups_registro ORDER BY id DESC LIMIT 100").fetchall()
        u = lambda tp: c.execute("SELECT max(created_at) m FROM backups_registro WHERE tipo=%s AND resultado='sucesso'", (tp,)).fetchone()["m"]
        ub, ut = u("backup"), u("teste_restauracao")
        em_dia = lambda x, dias: bool(x) and c.execute("SELECT %s > now() - make_interval(days => %s) ok", (x, dias)).fetchone()["ok"]
        return jsonify(dict(registros=rows, ultimo_backup=ub, ultimo_teste_restauracao=ut, backup_em_dia=em_dia(ub, 7), teste_em_dia=em_dia(ut, 90)))

@app.get("/api/seguranca/alertas")
@so_admin
def alertas_seguranca():
    """Resumo das últimas 24 h para o secretário monitorar tentativas de acesso indevido (login e Portal do Membro)."""
    with conn() as c:
        r = c.execute("""SELECT count(*) FILTER (WHERE operacao='login_falha') falhas_login,
                                count(*) FILTER (WHERE operacao='conta_bloqueada') bloqueios,
                                count(*) FILTER (WHERE operacao IN ('login_limitado_ip','portal_entrada_limitada')) origens_limitadas,
                                count(*) FILTER (WHERE operacao='portal_entrada_falha') portal_falhas,
                                count(DISTINCT ip) FILTER (WHERE resultado<>'sucesso') origens_com_falha
                         FROM auditoria WHERE created_at > now() - interval '24 hours'""").fetchone()
        r["contas_bloqueadas_agora"] = c.execute("SELECT count(*) n FROM usuarios WHERE bloqueado").fetchone()["n"]
    return jsonify(r)

@app.get("/api/auditoria")
@so_admin
def api_auditoria():
    """Uma página da auditoria, só leitura. Sem ate_id é uma consulta nova: conta o total e fixa o teto;
    ao paginar, o teto evita que eventos novos desloquem as linhas e que o total seja recontado."""
    a = request.args; w, p = [], []
    if a.get("operacao"): w.append("operacao ILIKE %s"); p.append("%" + a["operacao"].strip() + "%")
    if a.get("usuario"):
        w.append("(usuario_nome ILIKE %s OR registro_id ILIKE %s OR usuario_id IN (SELECT id FROM usuarios WHERE login ILIKE %s))"); p += ["%" + a["usuario"].strip() + "%"] * 3
    if a.get("resultado") in ("sucesso", "falha", "negado"): w.append("resultado=%s"); p.append(a["resultado"])
    de, ate = parse_data(a.get("de")), parse_data(a.get("ate"))
    # a conversão de fuso fica no valor, não na coluna, para o índice de created_at ser usado
    if de: w.append("created_at >= (%s::date::timestamp AT TIME ZONE 'America/Sao_Paulo')"); p.append(de)
    if ate: w.append("created_at < ((%s::date + 1)::timestamp AT TIME ZONE 'America/Sao_Paulo')"); p.append(ate)
    por = min(max(_int(a.get("por"), 50), 1), 200); pag = max(_int(a.get("pagina"), 1), 1)
    teto, total = _int(a.get("ate_id")), None
    with conn() as c:
        nova = teto <= 0
        if nova: teto = c.execute("SELECT coalesce(max(id),0) n FROM auditoria").fetchone()["n"]
        w.append("id <= %s"); p.append(teto)
        cond = " WHERE " + " AND ".join(w)
        if nova: total = c.execute("SELECT count(*) n FROM auditoria" + cond, p).fetchone()["n"]
        # exibe o login atual de quem agiu (o registro gravado não é alterado); sem conta vinculada, vale o que foi gravado
        rows = c.execute("SELECT id,created_at,COALESCE((SELECT login FROM usuarios u WHERE u.id=auditoria.usuario_id),usuario_nome) usuario_nome,"
                         "perfil,operacao,entidade,registro_id,resultado FROM auditoria" + cond +
                         " ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s", p + [por, (pag - 1) * por]).fetchall()
    resp = jsonify(rows)
    if nova: resp.headers["X-Total-Count"] = str(total); resp.headers["X-Audit-Teto"] = str(teto)
    return resp

@app.get("/api/auditoria/<int:id>")
@so_admin
def api_auditoria_detalhe(id):
    """Detalhes de um registro, lidos somente quando o administrador pede."""
    with conn() as c:
        r = c.execute("SELECT motivo,depois,ip FROM auditoria WHERE id=%s", (id,)).fetchone()
    return jsonify(r) if r else (jsonify(erro="Registro não encontrado."), 404)

# ---------------------------------------------------------------- PORTAL DO MEMBRO
# O membro (conta de perfil "membro") só enxerga e altera o PRÓPRIO cadastro. O vínculo conta -> cadastro vem do banco
# (usuarios.membro_id, gravado só pelo servidor ao liberar o acesso); nenhum id de membro é aceito do navegador.
# A liberação, a revogação e a nova senha temporária são EXCLUSIVAS do administrador (@so_admin).
SENHA_ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"   # sem 0/O/1/l/I (evita erro ao digitar)

def gerar_senha(n=12):
    """Senha inicial aleatória (secrets, 12 caracteres) com maiúscula, minúscula e número."""
    while True:
        s = "".join(secrets.choice(SENHA_ALFABETO) for _ in range(n))
        if any(x.islower() for x in s) and any(x.isupper() for x in s) and any(x.isdigit() for x in s): return s

def gerar_login(c, nome):
    """Login legível e único: primeiro.ultimo + 3 dígitos (ex.: maria.souza482)."""
    ascii_ = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    partes = re.sub(r"[^a-z0-9 ]", "", ascii_).split()
    base = (partes[0] + "." + partes[-1] if len(partes) > 1 else partes[0] if partes else "membro")[:30]
    for _ in range(30):
        cand = f"{base}{secrets.randbelow(900) + 100}"
        if not c.execute("SELECT 1 FROM usuarios WHERE login=%s", (cand,)).fetchone(): return cand
    return "membro" + secrets.token_hex(4)

def so_membro(f):
    @wraps(f)
    def w(*a, **k):
        if not g.membro_id and not getattr(g, "novo", False):
            return (jsonify(erro="Recurso exclusivo do portal do membro."), 403) if request.path.startswith("/api") else redirect("/")
        return f(*a, **k)
    return w

def _log_acesso(c, membro_id, acao):
    c.execute("INSERT INTO membro_acesso_log(membro_id,acao,por_id,por_nome) VALUES(%s,%s,%s,%s)", (membro_id, acao, session["uid"], session["nome"]))
    audit(c, "membro_acesso_" + acao, "membros", membro_id)

# ----- administrador: liberar / revogar / nova senha temporária
@app.get("/api/membros/<int:id>/acesso")
@so_admin
def ver_acesso(id):
    with conn() as c:
        if not c.execute("SELECT 1 FROM membros WHERE id=%s AND excluido_em IS NULL", (id,)).fetchone(): return jsonify(erro="Membro não encontrado."), 404
        a = c.execute("""SELECT a.situacao,a.liberado_em,a.liberado_por_nome,a.revogado_em,a.revogado_por_nome,a.ultimo_acesso_em,u.login,u.trocar_senha
                         FROM membro_acesso a JOIN usuarios u ON u.id=a.usuario_id WHERE a.membro_id=%s""", (id,)).fetchone()
        log = c.execute("SELECT acao,por_nome,created_at FROM membro_acesso_log WHERE membro_id=%s ORDER BY id DESC LIMIT 20", (id,)).fetchall()
        alt = c.execute("SELECT usuario_nome,campos,created_at FROM membro_alteracoes WHERE membro_id=%s ORDER BY id DESC LIMIT 20", (id,)).fetchall()
    return jsonify(situacao=a["situacao"] if a else "nao_liberado", acesso=a, log=log, alteracoes=alt)

def _emitir_credenciais(id, modo):
    """modo 'liberar': cria (ou reativa) a conta do membro · modo 'nova_senha': nova senha temporária de um acesso ativo.
    A senha só existe em memória: vai para o banco como HASH e para a resposta desta requisição (nunca para log)."""
    senha = gerar_senha(); h = generate_password_hash(senha)
    for _ in range(5):
        try:
            with conn() as c:
                m = c.execute("SELECT id,nome FROM membros WHERE id=%s AND excluido_em IS NULL FOR UPDATE", (id,)).fetchone()
                if not m: return jsonify(erro="Membro não encontrado."), 404
                a = c.execute("SELECT usuario_id,situacao FROM membro_acesso WHERE membro_id=%s FOR UPDATE", (id,)).fetchone()
                if modo == "nova_senha" and not (a and a["situacao"] == "ativo"):
                    return jsonify(erro="O acesso precisa estar ativo para gerar uma nova senha temporária."), 409
                if modo == "liberar" and a and a["situacao"] == "ativo":
                    return jsonify(erro="O acesso deste membro já está ativo. Para entregar outra senha, use “Gerar nova senha temporária”."), 409
                if a:   # conta já vinculada: mantém o mesmo login
                    uid = a["usuario_id"]
                    c.execute("UPDATE usuarios SET senha_hash=%s,ativo=true,trocar_senha=true,nome=%s,updated_at=now() WHERE id=%s", (h, m["nome"], uid))   # não mexe no bloqueio: só o botão Desbloquear acesso libera
                    login = c.execute("SELECT login FROM usuarios WHERE id=%s", (uid,)).fetchone()["login"]
                    if modo == "liberar":
                        c.execute("UPDATE membro_acesso SET situacao='ativo',liberado_em=now(),liberado_por=%s,liberado_por_nome=%s,senha_gerada_em=now(),"
                                  "revogado_em=NULL,revogado_por=NULL,revogado_por_nome=NULL WHERE membro_id=%s", (session["uid"], session["nome"], id))
                    else:
                        c.execute("UPDATE membro_acesso SET senha_gerada_em=now() WHERE membro_id=%s", (id,))
                else:   # primeira liberação: cria a conta vinculada ao cadastro
                    login = gerar_login(c, m["nome"])
                    uid = c.execute("INSERT INTO usuarios(nome,login,senha_hash,perfil,ativo,membro_id,trocar_senha) VALUES(%s,%s,%s,'membro',true,%s,true) RETURNING id",
                                    (m["nome"], login, h, id)).fetchone()["id"]
                    c.execute("INSERT INTO membro_acesso(membro_id,usuario_id,situacao,liberado_por,liberado_por_nome) VALUES(%s,%s,'ativo',%s,%s)", (id, uid, session["uid"], session["nome"]))
                _log_acesso(c, id, "liberou" if modo == "liberar" else "nova_senha")
            resp = jsonify(login=login, senha=senha, nome=m["nome"])
            resp.headers["Cache-Control"] = "no-store"
            return resp
        except psycopg.errors.UniqueViolation:
            continue   # login sorteado já existe (raríssimo): sorteia outro
    return jsonify(erro="Não foi possível gerar o login. Tente novamente."), 500

@app.post("/api/membros/<int:id>/acesso/liberar")
@so_admin
def liberar_acesso(id): return _emitir_credenciais(id, "liberar")

@app.post("/api/membros/<int:id>/acesso/nova-senha")
@so_admin
def nova_senha_acesso(id): return _emitir_credenciais(id, "nova_senha")

@app.post("/api/membros/<int:id>/acesso/revogar")
@so_admin
def revogar_acesso(id):
    with conn() as c:
        a = c.execute("SELECT usuario_id,situacao FROM membro_acesso WHERE membro_id=%s FOR UPDATE", (id,)).fetchone()
        if not a or a["situacao"] != "ativo": return jsonify(erro="Este membro não tem acesso ativo."), 409
        c.execute("UPDATE membro_acesso SET situacao='revogado',revogado_em=now(),revogado_por=%s,revogado_por_nome=%s WHERE membro_id=%s", (session["uid"], session["nome"], id))
        # conta desativada + senha trocada por uma aleatória que ninguém conhece: novos logins e sessões abertas caem na hora
        c.execute("UPDATE usuarios SET ativo=false,senha_hash=%s,updated_at=now() WHERE id=%s", (generate_password_hash(secrets.token_urlsafe(32)), a["usuario_id"]))
        _log_acesso(c, id, "revogou")   # o cadastro e todo o histórico do membro permanecem intactos
    return jsonify(ok=True)

# ----- membro: tela, leitura, atualização, foto e senha
# Campos que o MEMBRO pode alterar. Tudo que não está aqui (status da membresia, cargo, congregação, datas oficiais...) é ignorado.
PORTAL_EDITAVEIS = ["nome", "data_nascimento", "sexo", "estado_civil", "cpf", "sem_cpf", "cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf", "congregacao_id", "data_conversao", "data_batismo"]
PORTAL_ROTULOS = dict(nome="Nome completo", data_nascimento="Data de nascimento", sexo="Sexo", estado_civil="Estado civil", cpf="CPF", sem_cpf="Não possui CPF", cep="CEP", logradouro="Logradouro", congregacao_id="Congregação",
                      numero="Número", complemento="Complemento", bairro="Bairro", cidade="Cidade", uf="UF", data_conversao="Data de conversão", data_batismo="Data de batismo", foto="Foto")

def validar_portal(d):
    """Mesmas regras do cadastro feito pela secretaria, mas só para os campos que o membro pode alterar."""
    erros, v = [], {}
    campos = v["_campos"] = {}
    def s(k):
        x = d.get(k); return x.strip() if isinstance(x, str) else ""
    def erro(k, msg): erros.append(msg); campos[msg] = k
    def obr(k, rot): erro(k, f"{rot}: campo obrigatório.")
    v["nome"] = " ".join(s("nome").split())
    if not v["nome"]: obr("nome", "Nome completo")
    elif len(v["nome"]) > 200: erro("nome", "Nome muito longo (máximo de 200 caracteres).")
    for k in ("data_nascimento", "data_conversao", "data_batismo"):
        rot = ROT_DATAS[k]; dt = parse_data(s(k))
        if dt is False or (dt and dt.year < 1900): erro(k, f"{rot} inválida."); dt = None
        elif dt and k == "data_nascimento" and dt > date.today(): erro(k, "A data de nascimento não pode ser futura."); dt = None
        v[k] = dt
    if not s("data_nascimento"): obr("data_nascimento", "Data de nascimento")
    for k, lista, rot in (("sexo", SEXOS, "Sexo"), ("estado_civil", ESTADOS_CIVIS, "Estado civil")):
        v[k] = s(k) or None
        if not v[k]: obr(k, rot)
        elif v[k] not in lista: erro(k, f"{rot} inválido."); v[k] = None
    cg = d.get("congregacao_id"); cg = str(cg).strip() if isinstance(cg, (int, str)) and not isinstance(cg, bool) else ""
    v["congregacao_id"] = None
    if not cg: obr("congregacao_id", "Congregação")
    else:
        v["congregacao_id"] = _int(cg, None)
        if v["congregacao_id"] is None: erro("congregacao_id", "Congregação inválida.")
    cpf = re.sub(r"\D", "", s("cpf")); v["cpf"] = None
    v["sem_cpf"] = d.get("sem_cpf") is True
    if v["sem_cpf"]:
        if s("cpf"): erro("cpf", "Desmarque “Não possui CPF” ou apague o CPF informado.")
    elif not cpf: obr("cpf", "CPF")
    elif not cpf_valido(cpf): erro("cpf", "CPF inválido.")
    else: v["cpf"] = f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"
    cep = re.sub(r"\D", "", s("cep")); v["cep"] = None
    if not s("cep"): obr("cep", "CEP")
    elif len(cep) != 8: erro("cep", "CEP inválido (use 8 dígitos).")
    else: v["cep"] = cep[:5] + "-" + cep[5:]
    v["uf"] = s("uf").upper() or None
    if not v["uf"]: obr("uf", "Estado (UF)")
    elif not re.fullmatch(r"[A-Z]{2}", v["uf"]): erro("uf", "UF inválida (2 letras)."); v["uf"] = None
    for k, rot in (("logradouro", "Rua / Logradouro"), ("complemento", "Complemento"), ("bairro", "Bairro"), ("cidade", "Cidade")):
        v[k] = " ".join(s(k).split()) or None
        if not v[k]: obr(k, rot)
        elif len(v[k]) > 200: erro(k, f"{rot}: máximo de 200 caracteres."); v[k] = None
    num = " ".join(s("numero").split()) or None
    sn = d.get("sem_numero") is True or (num or "").upper().replace(" ", "") in ("S/N", "SN", "S.N.")
    if sn:
        if num and num.upper().replace(" ", "") not in ("S/N", "SN", "S.N."): erro("numero", "Desmarque “Sem número (S/N)” ou apague o número informado.")
        v["numero"] = "S/N"
    elif not num: obr("numero", "Número"); v["numero"] = None
    elif len(num) > 200: erro("numero", "Número: máximo de 200 caracteres."); v["numero"] = None
    else: v["numero"] = num
    return v, erros

def _norm(x):
    if x is None or x == "": return None
    return x.isoformat() if hasattr(x, "isoformat") else x

def _ver_valor(k, x):
    """Valor como texto para o registro de alterações (CPF sempre mascarado: proteção de dados)."""
    if x is None or x == "": return None
    if k == "cpf": return "***." + str(x)[4:7] + ".***-**"
    if k == "sem_cpf": return "Sim" if x else "Não"
    return x.isoformat() if hasattr(x, "isoformat") else str(x)

def _erro_cong_portal(c, cid, atual_id=None):
    """A congregação escolhida no portal precisa existir e estar ativa (ou ser a que o membro já tem)."""
    if c.execute("SELECT 1 FROM congregacoes WHERE id=%s AND (ativo OR id=%s)", (cid, atual_id or 0)).fetchone(): return None
    return jsonify(erros=[dict(msg="Selecione uma congregação válida.", campo="congregacao_id")]), 400

def _dif_cong(c, dif):
    """No registro de alterações a congregação aparece pelo NOME (não pelo número interno)."""
    d = dif.get("congregacao_id")
    if not d: return
    ids = [int(x) for x in (d["antes"], d["depois"]) if x]
    nomes = {str(r["id"]): r["nome"] for r in c.execute("SELECT id,nome FROM congregacoes WHERE id = ANY(%s::int[])", (ids,)).fetchall()}
    for k in ("antes", "depois"):
        if d[k]: d[k] = nomes.get(str(d[k]), d[k])

@app.get("/portal")
@so_membro
def portal():
    novo = getattr(g, "novo", False)
    with conn() as c:
        m = {"nome": ""} if novo else c.execute("SELECT nome FROM membros WHERE id=%s", (g.membro_id,)).fetchone()
    cod = getattr(g, "codigo", False)
    return render_template("portal.html", csrf=csrf(), nome=m["nome"], primeiro_nome=(m["nome"].split() or [""])[0], novo=novo, trocar=g.trocar_senha, sexos=SEXOS, estados_civis=ESTADOS_CIVIS,
                           envio=novo, sair="/membro/sair" if cod else "/logout", entrada="/membro" if cod else "/login")

@app.get("/api/portal/meu-cadastro")
@so_membro
def portal_ver():
    if getattr(g, "novo", False):   # cadastro novo: formulário em branco
        out = {k: None for k in PORTAL_EDITAVEIS}; out["sem_cpf"] = False; out["cpf"] = g.cpf_liberado; out["leitura"] = {}; out["tem_foto"], out["foto_v"] = False, None
        with conn() as c: out["congregacoes"] = c.execute("SELECT id,nome FROM congregacoes WHERE ativo ORDER BY nome").fetchall()
        return jsonify(out)
    with conn() as c:
        m = c.execute("SELECT m.*,cg.nome congregacao FROM membros m LEFT JOIN congregacoes cg ON cg.id=m.congregacao_id WHERE m.id=%s AND m.excluido_em IS NULL", (g.membro_id,)).fetchone()
        if not m: return jsonify(erro="Cadastro não encontrado."), 404
        f = c.execute("SELECT EXTRACT(EPOCH FROM atualizado_em)::bigint v FROM membro_foto WHERE membro_id=%s", (g.membro_id,)).fetchone()
        congs = c.execute("SELECT id,nome FROM congregacoes WHERE ativo OR id=%s ORDER BY nome", (m["congregacao_id"] or 0,)).fetchall()
    out = {k: m[k] for k in PORTAL_EDITAVEIS}; out["congregacoes"] = congs
    # somente leitura: situação eclesiástica oficial é da secretaria
    out["leitura"] = {k: m[k] for k in ("status_membresia", "cargo", "data_chegada", "data_recebimento")}
    out["tem_foto"], out["foto_v"] = bool(f), (f["v"] if f else None)
    with conn() as c:   # acompanhamento: situação das últimas solicitações do próprio membro
        out["solicitacoes"] = c.execute("""SELECT situacao,enviada_em,decidida_em,CASE WHEN situacao='recusada' THEN justificativa END justificativa
                                            FROM portal_fichas WHERE membro_id=%s ORDER BY id DESC LIMIT 5""", (g.membro_id,)).fetchall()
    return jsonify(out)

@app.get("/api/portal/foto")
@so_membro
def portal_foto():
    if getattr(g, "novo", False): return jsonify(erro="Foto não encontrada."), 404
    with conn() as c:
        r = c.execute("SELECT imagem,tipo,EXTRACT(EPOCH FROM atualizado_em)::bigint v FROM membro_foto WHERE membro_id=%s", (g.membro_id,)).fetchone()
    if not r: return jsonify(erro="Foto não encontrada."), 404
    resp = Response(bytes(r["imagem"]), mimetype=r["tipo"])
    resp.headers["X-Content-Type-Options"] = "nosniff"; resp.headers["Content-Disposition"] = "inline"
    return resp

NOVOS_MAX = 30   # no máximo 30 cadastros novos por hora pelo portal (evita encher o sistema de cadastros falsos)

def _dados_ficha(v):
    """Valores enviados pelo membro, prontos para o JSON da ficha (datas em texto)."""
    return {k: (v[k].isoformat() if hasattr(v[k], "isoformat") else v[k]) for k in PORTAL_EDITAVEIS}

def _portal_criar(v, foto):
    """Membro entrou com a senha do portal e escolheu fazer o PRÓPRIO cadastro. Nada vai para o cadastro oficial: a ficha fica
    PENDENTE até a Secretaria conferir e aprovar (aí nasce 'Ativo', sem Status da Membresia, sem cargo) ou recusar com justificativa."""
    with conn() as c:
        if c.execute("SELECT count(*) n FROM portal_fichas WHERE tipo='novo_cadastro' AND enviada_em > now() - interval '1 hour'").fetchone()["n"] >= NOVOS_MAX:
            return jsonify(erros=[dict(msg="Muitos cadastros foram enviados agora. Tente novamente em alguns minutos ou fale com o secretário.")]), 429
        er = _erro_cong_portal(c, v["congregacao_id"])
        if er: return er
        if v["cpf"] and c.execute("SELECT 1 FROM membros WHERE cpf=%s AND excluido_em IS NULL", (v["cpf"],)).fetchone():
            return jsonify(erros=[dict(msg="Este CPF já está cadastrado. Volte ao início e use “Atualizar meu cadastro” com o seu CPF, ou fale com o secretário.", campo="cpf")]), 400
        dif = {k: dict(antes=None, depois=_ver_valor(k, v[k])) for k in PORTAL_EDITAVEIS if v[k] not in (None, "", False)}
        _dif_cong(c, dif)
        if v["cpf"]:   # novo envio do mesmo CPF substitui o pendente anterior (que continua guardado)
            c.execute("UPDATE portal_fichas SET situacao='substituida',decidida_em=now(),justificativa='Substituída por um novo envio do membro' WHERE tipo='novo_cadastro' AND situacao='pendente' AND dados->>'cpf'=%s", (v["cpf"],))
        fid = c.execute("INSERT INTO portal_fichas(tipo,dados,foto,foto_tipo,enviada_por_nome) VALUES('novo_cadastro',%s,%s,%s,%s) RETURNING id",
                        (Jsonb(_dados_ficha(v)), foto[0] if foto else None, foto[1] if foto else None, v["nome"])).fetchone()["id"]
        if foto: dif["foto"] = dict(antes=None, depois="Nova foto enviada")
        audit(c, "portal_ficha_enviada", "portal_fichas", fid, depois=dict(tipo="novo_cadastro", campos=list(dif)), usuario_id=None, usuario_nome=v["nome"])
    return jsonify(ok=True, alterados=len(dif), novo=True, pendente=True)

@app.put("/api/portal/meu-cadastro")
@so_membro
def portal_salvar():
    if (request.content_length or 0) > 4 * 1024 * 1024: return jsonify(erros=[dict(msg="Os dados enviados são grandes demais.")]), 413
    d = request.get_json(silent=True)
    if not isinstance(d, dict): d = {}
    envio = getattr(g, "novo", False)
    if envio: d = dict(d, cpf=g.cpf_liberado, sem_cpf=False)   # só o CPF liberado pela Secretaria
    v, erros = validar_portal(d)   # qualquer "id"/"membro_id" enviado é ignorado: só vale o vínculo da conta, vindo do banco
    foto = None
    if d.get("foto"):
        foto = validar_foto(d["foto"])
        if foto[2]: erros.append(foto[2])
    if erros: return jsonify(erros=[dict(msg=m, campo=v["_campos"].get(m)) for m in erros]), 400
    if envio and not g.membro_id: return _portal_criar(v, foto)
    with conn() as c:   # uma transação: a ficha pendente (com a foto) ou nada. O cadastro oficial NÃO é tocado aqui.
        a = c.execute("SELECT * FROM membros WHERE id=%s AND excluido_em IS NULL FOR UPDATE", (g.membro_id,)).fetchone()
        if not a: return jsonify(erro="Cadastro não encontrado."), 404
        if a["retencao_estado"] == "bloqueado_administrativo": return jsonify(erro="O seu cadastro está temporariamente bloqueado para alterações. Procure a Secretaria."), 423
        er = _erro_cong_portal(c, v["congregacao_id"], a["congregacao_id"])
        if er: return er
        if v["cpf"] and c.execute("SELECT 1 FROM membros WHERE cpf=%s AND id<>%s AND excluido_em IS NULL", (v["cpf"], g.membro_id)).fetchone():
            return jsonify(erros=[dict(msg="Este CPF já está cadastrado para outra pessoa. Procure a secretaria.", campo="cpf")]), 400
        if envio:   # formulário em branco: campo opcional vazio não significa apagar o que já existe
            for k in ("data_conversao", "data_batismo", "complemento"):
                if not v[k]: v[k] = a[k]
        # compara os valores REAIS; a máscara do CPF vale só para o que é gravado em registros de consulta
        dif = {k: dict(antes=_ver_valor(k, a[k]), depois=_ver_valor(k, v[k])) for k in PORTAL_EDITAVEIS if _norm(a[k]) != _norm(v[k])}
        _dif_cong(c, dif)
        tem_foto = bool(c.execute("SELECT 1 FROM membro_foto WHERE membro_id=%s", (g.membro_id,)).fetchone())
        remover = d.get("foto_remover") is True and tem_foto and not foto
        if foto: dif["foto"] = dict(antes="Com foto" if tem_foto else None, depois="Nova foto enviada")
        elif remover: dif["foto"] = dict(antes="Com foto", depois="Foto removida")
        if not dif: return jsonify(ok=True, alterados=1, novo=True, pendente=True) if envio else jsonify(ok=True, alterados=0)
        c.execute("UPDATE portal_fichas SET situacao='substituida',decidida_em=now(),justificativa='Substituída por um novo envio do membro' WHERE membro_id=%s AND situacao='pendente'", (g.membro_id,))
        fid = c.execute("INSERT INTO portal_fichas(tipo,membro_id,dados,foto,foto_tipo,remover_foto,enviada_por_nome,enviada_por_usuario_id) VALUES('atualizacao',%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                        (g.membro_id, Jsonb(_dados_ficha(v)), foto[0] if foto else None, foto[1] if foto else None, remover, v["nome"], None if getattr(g, "codigo", False) else session.get("uid"))).fetchone()["id"]
        audit(c, "portal_ficha_enviada", "portal_fichas", fid, depois=dict(tipo="atualizacao", membro_id=g.membro_id, campos=list(dif)),
              usuario_id=None if getattr(g, "codigo", False) else session.get("uid"), usuario_nome=v["nome"])
    if envio: return jsonify(ok=True, alterados=1, novo=True, pendente=True)   # resposta não revela o que já havia
    return jsonify(ok=True, alterados=len(dif), pendente=True)

def _campos_ficha(c, f):
    """Lista antes/depois de uma ficha, para a Secretaria conferir (CPF mascarado)."""
    dados = f["dados"]
    if f["tipo"] == "novo_cadastro": ant = {}
    elif f["situacao"] == "aprovada" and f["dados_anteriores"]: ant = f["dados_anteriores"]
    else: ant = c.execute("SELECT * FROM membros WHERE id=%s", (f["membro_id"],)).fetchone() or {}
    dif = {k: dict(antes=_ver_valor(k, ant.get(k)), depois=_ver_valor(k, dados.get(k))) for k in PORTAL_EDITAVEIS if _norm(ant.get(k)) != _norm(dados.get(k)) and (ant or dados.get(k) not in (None, "", False))}
    _dif_cong(c, dif)
    return [dict(campo=k, rotulo=PORTAL_ROTULOS[k], antes=x["antes"], depois=x["depois"]) for k, x in dif.items()]

@app.get("/api/portal/fichas")
@so_admin
def fichas_lista():
    sit = request.args.get("situacao", "pendente")
    w, p = ("", ()) if sit == "todas" else ("WHERE f.situacao=%s", (sit if sit in ("pendente", "aprovada", "recusada", "substituida") else "pendente",))
    with conn() as c:
        return jsonify(c.execute(f"""SELECT f.id,f.tipo,f.situacao,f.enviada_em,f.enviada_por_nome,f.membro_id,m.nome membro_nome,f.decidida_em,f.decidida_por_nome,f.justificativa,
                                     (f.foto IS NOT NULL OR f.remover_foto) tem_foto FROM portal_fichas f LEFT JOIN membros m ON m.id=f.membro_id {w} ORDER BY f.id DESC LIMIT 200""", p).fetchall())

@app.get("/api/portal/fichas/<int:id>")
@so_admin
def ficha_detalhe(id):
    with conn() as c:
        f = c.execute("SELECT * FROM portal_fichas WHERE id=%s", (id,)).fetchone()
        if not f: return jsonify(erro="Ficha não encontrada."), 404
        out = {k: f[k] for k in ("id", "tipo", "situacao", "enviada_em", "enviada_por_nome", "membro_id", "decidida_em", "decidida_por_nome", "justificativa", "membro_criado_id")}
        out["campos"] = _campos_ficha(c, f); out["foto_nova"] = f["foto"] is not None; out["remover_foto"] = f["remover_foto"]
        out["dados"] = f["dados"]   # o que o membro enviou: a Secretaria confere no formulário de membro (administrador apenas)
        audit(c, "portal_ficha_consultada", "portal_fichas", id)   # a ficha traz dados pessoais completos
    return jsonify(out)

@app.get("/api/portal/fichas/<int:id>/foto")
@so_admin
def ficha_foto(id):
    with conn() as c:
        f = c.execute("SELECT foto,foto_tipo FROM portal_fichas WHERE id=%s", (id,)).fetchone()
        if not f or not f["foto"]: return jsonify(erro="Foto não encontrada."), 404
        audit(c, "portal_ficha_foto_consultada", "portal_fichas", id)
    resp = Response(bytes(f["foto"]), mimetype=f["foto_tipo"]); resp.headers["Content-Disposition"] = "inline"
    return resp

@app.post("/api/portal/fichas/<int:id>/aprovar")
@so_admin
def ficha_aprovar(id):
    """Concluir conferência e efetivar cadastro. É o ÚNICO caminho de aprovação de uma ficha do portal: o formulário completo de
    membro, conferido e complementado pela Secretaria (situação da membresia, congregação, cargo, histórico...), com as mesmas
    validações do cadastro manual. Não existe aprovação direta: pedido sem o formulário é negado aqui no servidor (e fica na auditoria)."""
    corpo = request.get_json(silent=True)
    if not isinstance(corpo, dict) or "nome" not in corpo:
        with conn() as c:
            audit(c, "portal_ficha_aprovacao_direta_negada", "portal_fichas", id, resultado="negado", motivo="Tentativa de aprovar sem a conferência pelo formulário completo")
        return jsonify(erro="A ficha só pode ser efetivada pela conferência no formulário completo de cadastro. Use “Verificar cadastro”, complete os dados da Secretaria e conclua a conferência."), 400
    return _aprovar_com_formulario(id, corpo)

def _aprovar_com_formulario(id, d):
    """A ficha abre no formulário de membro; a Secretaria verifica, completa (situação, cargo, histórico, como chegou à igreja...) e conclui a conferência.
    Mesmas validações do cadastro de membro. Tudo numa transação: cadastro, foto, histórico e decisão, ou nada."""
    if (request.content_length or 0) > 4 * 1024 * 1024: return jsonify(erros=[dict(msg="Os dados enviados são grandes demais.")]), 413
    v, erros = validar_membro(d)
    novos, e2 = validar_historico(d.get("historico_novo") or [])
    erros += e2
    foto = None
    if d.get("foto"):
        foto = validar_foto(d["foto"])
        if foto[2]: erros.append(foto[2])
    if erros: return jsonify(erros=[dict(msg=m, campo=v["_campos"].get(m)) for m in erros]), 400
    try:
        with conn() as c:
            f = c.execute("SELECT * FROM portal_fichas WHERE id=%s FOR UPDATE", (id,)).fetchone()
            if not f: return jsonify(erro="Ficha não encontrada."), 404
            if f["situacao"] != "pendente": return jsonify(erro="Esta ficha já foi decidida."), 409
            novo = f["tipo"] == "novo_cadastro"; quem = f["enviada_por_nome"]; dados = f["dados"]
            a = {} if novo else c.execute("SELECT * FROM membros WHERE id=%s AND excluido_em IS NULL FOR UPDATE", (f["membro_id"],)).fetchone()
            if a is None: return jsonify(erro="O cadastro oficial deste membro não está mais ativo."), 409
            if v["congregacao_id"] and not c.execute("SELECT 1 FROM congregacoes WHERE id=%s AND (ativo OR id=%s)", (v["congregacao_id"], a.get("congregacao_id") or 0)).fetchone():
                return jsonify(erros=[dict(msg="Selecione uma congregação ativa.", campo="congregacao_id")]), 400
            vals = [v[k] for k in COLS_MEMBRO]
            # número de identificação: obrigatório para efetivar um cadastro NOVO (a ficha do portal chega sem ele); numa atualização de
            # membro antigo sem número a regularização é gradual e não bloqueia a aprovação
            num, modo_num, er_num = resolver_numid(c, d, None if novo else a, novo=novo)
            if er_num: return er_num
            if novo:
                if v["cpf"] and c.execute("SELECT 1 FROM membros WHERE cpf=%s AND excluido_em IS NULL", (v["cpf"],)).fetchone():
                    return jsonify(erro="Já existe um cadastro com este CPF. Recuse a ficha ou ajuste o cadastro existente."), 409
                mid = c.execute("INSERT INTO membros(" + ",".join(COLS_MEMBRO) + ",numero_identificacao,nome_busca) VALUES(" + ",".join(["%s"] * (len(COLS_MEMBRO) + 1)) + ",f_unaccent(%s)) RETURNING id", vals + [num, v["nome"]]).fetchone()["id"]
                ant = None
            else:
                mid = f["membro_id"]
                if v["cpf"] and c.execute("SELECT 1 FROM membros WHERE cpf=%s AND id<>%s AND excluido_em IS NULL", (v["cpf"], mid)).fetchone():
                    return jsonify(erro="Este CPF já está em outro cadastro."), 409
                ant = {k: (a[k].isoformat() if hasattr(a[k], "isoformat") else a[k]) for k in PORTAL_EDITAVEIS}
                c.execute("UPDATE membros SET " + ",".join(k + "=%s" for k in COLS_MEMBRO) + ",nome_busca=f_unaccent(%s),updated_at=now() WHERE id=%s", vals + [v["nome"], mid])
                if num is not None: c.execute("UPDATE membros SET numero_identificacao=%s WHERE id=%s", (num, mid))
                if "nome" in v and v["nome"] != a["nome"]: c.execute("UPDATE usuarios SET nome=%s,updated_at=now() WHERE membro_id=%s", (v["nome"], mid))
            # foto: a da Secretaria (se trocou) > a enviada pelo membro > remoção pedida; "foto_remover" = fica sem foto
            # (a imagem da ficha é descartada pelo próprio banco quando a ficha é decidida, logo abaixo; a foto do membro nunca guarda versões)
            foto_dif = None
            if foto and not foto[2]:
                foto_dif = "Foto substituída" if gravar_foto(c, mid, foto[0], foto[1]) else "Nova foto"
            elif d.get("foto_remover") is True:
                if apagar_foto(c, mid): foto_dif = "Foto removida"
            elif f["foto"]:
                foto_dif = "Foto substituída (enviada pelo membro)" if gravar_foto(c, mid, bytes(f["foto"]), f["foto_tipo"]) else "Nova foto enviada pelo membro"
            elif f["remover_foto"]:
                if apagar_foto(c, mid): foto_dif = "Foto removida a pedido do membro"
            # o que o MEMBRO enviou (registro das alterações feitas pelo próprio membro) e o que foi APLICADO (auditoria)
            prop = {k: dict(antes=_ver_valor(k, a.get(k)), depois=_ver_valor(k, dados.get(k))) for k in PORTAL_EDITAVEIS if (novo and dados.get(k) not in (None, "", False)) or (not novo and _norm(a.get(k)) != _norm(dados.get(k)))}
            _dif_cong(c, prop)
            if foto_dif: prop["foto"] = dict(antes=None, depois=foto_dif)
            aplic = {k: dict(antes=_ver_valor(k, a.get(k)), depois=_ver_valor(k, v[k])) for k in COLS_MEMBRO if _norm(a.get(k)) != _norm(v[k])}
            if prop: c.execute("INSERT INTO membro_alteracoes(membro_id,usuario_id,usuario_nome,campos) VALUES(%s,%s,%s,%s)", (mid, f["enviada_por_usuario_id"], quem, Jsonb(prop)))
            origem = (f"Cadastro criado pelo próprio membro no Portal do Membro e conferido e aprovado por {session['nome']}." if novo else
                      f"Atualização cadastral feita pelo próprio membro no Portal do Membro, conferida e aprovada por {session['nome']}." + (" Campos alterados: " + ", ".join(PORTAL_ROTULOS.get(k, "Foto") for k in prop) + "." if prop else ""))
            c.execute("INSERT INTO historico_membro(membro_id,data,secretario_id,secretario_nome,descricao) VALUES(%s,%s,NULL,%s,%s)", (mid, date.today(), quem + " (membro, via portal)", origem))
            for dt, desc in novos:   # histórico que a Secretaria acrescentou ao conferir (autor = usuário logado)
                c.execute("INSERT INTO historico_membro(membro_id,data,secretario_id,secretario_nome,descricao) VALUES(%s,%s,%s,%s,%s)", (mid, dt, session["uid"], session["nome"], desc))
            if novos: aplic["historico_novo"] = dict(antes=None, depois=f"{len(novos)} registro(s) acrescentado(s) pela Secretaria")
            if num is not None: aplic["numero_identificacao"] = dict(antes=(a or {}).get("numero_identificacao"), depois=num)
            c.execute("UPDATE portal_fichas SET situacao='aprovada',decidida_em=now(),decidida_por=%s,decidida_por_nome=%s,dados_anteriores=%s,membro_criado_id=%s WHERE id=%s",
                      (session["uid"], session["nome"], Jsonb(ant) if ant is not None else None, mid if novo else None, id))
            audit(c, "portal_ficha_aprovada", "portal_fichas", id, antes=({k: _ver_valor(k, x) for k, x in ant.items()} if ant else None), depois=aplic)
            if num is not None: auditar_numid(c, mid, (a or {}).get("numero_identificacao"), num, modo_num)
    except psycopg.errors.UniqueViolation as e:
        if conflito_unico(e): return _erro_numid(MSG_NUMID_CONFLITO, 409)
        return jsonify(erros=[dict(msg="Já existe um membro cadastrado com este CPF.")]), 400
    return jsonify(ok=True, membro_id=mid)

@app.post("/api/portal/fichas/<int:id>/recusar")
@so_admin
def ficha_recusar(id):
    d = request.get_json(silent=True) or {}
    just = (d.get("justificativa") or "").strip()[:500] if isinstance(d.get("justificativa"), str) else ""
    if len(just) < 5: return jsonify(erro="Informe a justificativa da recusa (mínimo de 5 caracteres)."), 400
    with conn() as c:
        f = c.execute("UPDATE portal_fichas SET situacao='recusada',decidida_em=now(),decidida_por=%s,decidida_por_nome=%s,justificativa=%s WHERE id=%s AND situacao='pendente' RETURNING membro_id,enviada_por_nome",
                      (session["uid"], session["nome"], just, id)).fetchone()
        if not f: return jsonify(erro="Ficha não encontrada ou já decidida."), 409
        if f["membro_id"]:
            c.execute("INSERT INTO historico_membro(membro_id,data,secretario_id,secretario_nome,descricao) VALUES(%s,%s,%s,%s,%s)",
                      (f["membro_id"], date.today(), session["uid"], session["nome"], "Atualização cadastral enviada pelo membro no Portal foi recusada. Justificativa: " + just))
        audit(c, "portal_ficha_recusada", "portal_fichas", id, motivo=just)
    return jsonify(ok=True)

@app.post("/api/portal/senha")
@so_membro
def portal_senha():
    d = request.get_json(silent=True)
    if not isinstance(d, dict): d = {}
    atual, nova, conf = d.get("atual"), d.get("nova"), d.get("confirmacao")
    with conn() as c:
        u = c.execute("SELECT login,senha_hash FROM usuarios WHERE id=%s", (session["uid"],)).fetchone()
        if not isinstance(atual, str) or not check_password_hash(u["senha_hash"], atual): return jsonify(erros=[dict(msg="A senha atual não confere.", campo="atual")]), 400
        er = []
        if not isinstance(nova, str) or not 8 <= len(nova) <= 128: er.append(dict(msg="A nova senha deve ter entre 8 e 128 caracteres.", campo="nova"))
        elif not (re.search(r"[A-Za-z]", nova) and re.search(r"\d", nova)): er.append(dict(msg="A nova senha deve ter letras e números.", campo="nova"))
        elif check_password_hash(u["senha_hash"], nova) or nova.lower() == u["login"].lower(): er.append(dict(msg="Escolha uma senha diferente da atual e do seu login.", campo="nova"))
        elif nova != conf: er.append(dict(msg="A confirmação não é igual à nova senha.", campo="confirmacao"))
        if er: return jsonify(erros=er), 400
        novo = generate_password_hash(nova)
        c.execute("UPDATE usuarios SET senha_hash=%s,trocar_senha=false,updated_at=now() WHERE id=%s", (novo, session["uid"]))
        _log_acesso(c, g.membro_id, "troca_senha_inicial" if g.trocar_senha else "troca_senha")
    session["sv"] = _sv(novo)   # a sessão atual continua valida; qualquer outra sessão aberta com a senha antiga cai
    return jsonify(ok=True)

# ----- CHAVE GERAL + SENHA ÚNICA (Configuração > Portal do Membro)
# Administrador: liga/desliga o portal. Ligar gera uma senha aleatória de 8 dígitos, única para todos os membros enquanto
# estiver ativa. Desligar apaga a senha e derruba as sessões abertas. O membro informa a senha e (a) o CPF, para atualizar o
# cadastro que já existe, ou (b) escolhe fazer o PRÓPRIO cadastro novo. Só esse cadastro fica acessível na sessão (as 3 primeiras seções, nada mais).
def gerar_codigo_portal(anterior=None):
    while True:
        cod = "".join(secrets.choice("0123456789") for _ in range(8))
        if len(set(cod)) > 1 and cod != anterior: return cod   # evita 00000000, 11111111...

def _estado_portal(c):
    cf = c.execute("SELECT ativo,alterado_em,alterado_por_nome FROM portal_config WHERE id=1").fetchone()
    log = c.execute("SELECT acao,por_nome,created_at FROM portal_config_log ORDER BY id DESC LIMIT 10").fetchall()
    return dict(ativo=cf["ativo"], liberacoes=c.execute("SELECT l.id,l.cpf,l.liberado_em,l.liberado_por_nome,m.nome FROM portal_liberacoes l LEFT JOIN membros m ON m.cpf=l.cpf AND m.excluido_em IS NULL WHERE l.encerrado_em IS NULL ORDER BY l.id DESC").fetchall(), alterado_em=cf["alterado_em"], alterado_por=cf["alterado_por_nome"], log=log)

@app.get("/api/config/portal-membro")
@so_admin
def ver_portal_config():
    with conn() as c: return jsonify(_estado_portal(c))

@app.put("/api/config/portal-membro")
@so_admin
def salvar_portal_config():
    d = request.get_json(silent=True)
    if not isinstance(d, dict) or not isinstance(d.get("ativo"), bool): return jsonify(erro="Informe se o portal deve ficar ativado ou desativado."), 400
    with conn() as c:
        atual = c.execute("SELECT ativo FROM portal_config WHERE id=1 FOR UPDATE").fetchone()["ativo"]
        if d["ativo"] != atual:   # repetir o mesmo estado não troca a senha nem registra nada
            if d["ativo"]:
                c.execute("UPDATE portal_config SET ativo=true,codigo=%s,versao=versao+1,alterado_em=now(),alterado_por_nome=%s WHERE id=1", (gerar_codigo_portal(), session["nome"]))
            else:   # apaga a senha e sobe a versão: as sessões de membros abertas caem na próxima requisição
                c.execute("UPDATE portal_config SET ativo=false,codigo=NULL,versao=versao+1,alterado_em=now(),alterado_por_nome=%s WHERE id=1", (session["nome"],))
            c.execute("INSERT INTO portal_config_log(acao,por_id,por_nome) VALUES(%s,%s,%s)", ("ativou" if d["ativo"] else "desativou", session["uid"], session["nome"]))
            audit(c, "portal_ativado" if d["ativo"] else "portal_desativado", "portal_config", 1)
        return jsonify(_estado_portal(c))

def _cpf_fmt(x):
    d = re.sub(r"\D", "", x) if isinstance(x, str) else ""
    return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}" if cpf_valido(d) else None

def _cpf_do_corpo():
    d = request.get_json(silent=True)
    return _cpf_fmt(d.get("cpf")) if isinstance(d, dict) else None

def _membro_por_cpf(c, cpf):
    return c.execute("SELECT id,nome FROM membros WHERE cpf=%s AND excluido_em IS NULL", (cpf,)).fetchone()

@app.post("/api/config/portal-membro/liberar")
@so_admin
def portal_liberar():
    cpf = _cpf_do_corpo()
    if not cpf: return jsonify(erro="Informe um CPF válido."), 400
    with conn() as c:
        r = c.execute("INSERT INTO portal_liberacoes(cpf,liberado_por,liberado_por_nome) VALUES(%s,%s,%s) ON CONFLICT (cpf) WHERE encerrado_em IS NULL DO NOTHING RETURNING id",
                      (cpf, session["uid"], session["nome"])).fetchone()
        if not r: return jsonify(erro="Este CPF já está com o acesso liberado."), 409
        audit(c, "portal_cpf_liberado", "portal_liberacoes", r["id"], depois=dict(cpf=_ver_valor("cpf", cpf)))
        return jsonify(_estado_portal(c))

@app.post("/api/config/portal-membro/encerrar/<int:id>")
@so_admin
def portal_encerrar(id):
    with conn() as c:
        if not c.execute("UPDATE portal_liberacoes SET encerrado_em=now(),encerrado_por=%s,encerrado_por_nome=%s WHERE id=%s AND encerrado_em IS NULL RETURNING id",
                         (session["uid"], session["nome"], id)).fetchone(): return jsonify(erro="Este acesso já foi encerrado."), 409
        audit(c, "portal_cpf_encerrado", "portal_liberacoes", id)
        return jsonify(_estado_portal(c))

@app.post("/api/config/portal-membro/senha")
@so_admin
def portal_senha_gerar():
    """Gera ou redefine a senha individual. Aparece uma única vez; no banco fica só o hash."""
    cpf = _cpf_do_corpo()
    with conn() as c:
        m = cpf and _membro_por_cpf(c, cpf)
        if not m: return jsonify(erro="Não há cadastro com este CPF."), 404
        alfa = "abcdefghjkmnpqrstuvwxyz23456789"
        while True:
            senha = "".join(secrets.choice(alfa) for _ in range(10))
            if re.search("[a-z]", senha) and re.search("[0-9]", senha): break
        v = c.execute("""INSERT INTO portal_senhas(membro_id,senha_hash,gerada_por_nome) VALUES(%s,%s,%s)
                         ON CONFLICT (membro_id) DO UPDATE SET senha_hash=EXCLUDED.senha_hash, gerada_por_nome=EXCLUDED.gerada_por_nome,
                         gerada_em=now(), falhas=0, versao=portal_senhas.versao+1 RETURNING versao""", (m["id"], generate_password_hash(senha), session["nome"])).fetchone()["versao"]
        audit(c, "portal_senha_individual_gerada" if v == 1 else "portal_senha_individual_redefinida", "membros", m["id"])
    return jsonify(senha=senha, nome=m["nome"])

@app.post("/api/config/portal-membro/senha/revogar")
@so_admin
def portal_senha_revogar():
    cpf = _cpf_do_corpo()
    with conn() as c:
        m = cpf and _membro_por_cpf(c, cpf)
        if not m or not c.execute("UPDATE portal_senhas SET senha_hash=NULL, versao=versao+1 WHERE membro_id=%s AND senha_hash IS NOT NULL RETURNING membro_id", (m["id"],)).fetchone():
            return jsonify(erro="Não há senha ativa para este CPF."), 404
        audit(c, "portal_senha_individual_revogada", "membros", m["id"])
    return jsonify(ok=True, nome=m["nome"])

# ----- entrada do membro (pública: só mostra o formulário ou o aviso; nada do cadastro antes de conferir tudo)
FALHAS_MAX, FALHAS_JANELA, FALHAS_GLOBAL_MAX = 5, "15 minutes", 50   # 5 falhas em 15 min POR ORIGEM (IP) travam a entrada daquela origem; 50 no total é um freio geral (ataque de muitas origens)

_HASH_FALSO = generate_password_hash("sem-senha-cadastrada")   # mesmo tempo de resposta quando não há senha

@app.route("/membro", methods=["GET", "POST"])
def membro_entrada():
    ctx = dict(csrf=csrf(), msg="", indisponivel=False, campo=None, f={})
    status = 200
    with conn() as c:
        cf = c.execute("SELECT ativo,versao FROM portal_config WHERE id=1").fetchone()
        if not cf["ativo"]:
            ctx["indisponivel"] = True; ctx["msg"] = PORTAL_INDISPONIVEL
            status = 503 if request.method == "POST" else 200
        elif request.method == "POST":
            f = request.form; cpfd = re.sub(r"\D", "", f.get("cpf", "")); alterar = f.get("acao") == "alterar"
            ctx["f"] = dict(cpf=f.get("cpf", "")[:20])
            ip = _ip(); anon = dict(usuario_id=None, usuario_nome=None, perfil="membro (portal)")
            def falha(motivo, mid=None):
                c.execute("INSERT INTO portal_falhas(ip) VALUES(%s)", (ip,))
                audit(c, "portal_entrada_falha", "membros" if mid else "portal_config", mid or 1, resultado="falha", motivo=motivo, **anon)
            if (c.execute("SELECT count(*) n FROM portal_falhas WHERE ip=%s AND created_at > now() - %s::interval", (ip, FALHAS_JANELA)).fetchone()["n"] >= FALHAS_MAX
                    or c.execute("SELECT count(*) n FROM portal_falhas WHERE created_at > now() - %s::interval", (FALHAS_JANELA,)).fetchone()["n"] >= FALHAS_GLOBAL_MAX):
                audit(c, "portal_entrada_limitada", "portal_config", 1, resultado="negado", motivo="Limite de tentativas da origem atingido", **anon)
                ctx["msg"] = "Muitas tentativas erradas. Aguarde alguns minutos e tente novamente, ou fale com o secretário."; status = 429
            elif not cpf_valido(cpfd):
                ctx["msg"] = "Informe um CPF válido (11 dígitos)."; ctx["campo"] = "cpf"; status = 400
            else:
                cpf = _cpf_fmt(cpfd); m = _membro_por_cpf(c, cpf); mid = m["id"] if m else None
                if not alterar:   # envio: só com o CPF liberado pela Secretaria, sem senha
                    lib = c.execute("SELECT id FROM portal_liberacoes WHERE cpf=%s AND encerrado_em IS NULL", (cpf,)).fetchone()
                    if lib:
                        _abrir_sessao_portal(dict(t="envio", m=mid, cpf=cpf, r=lib["id"], v=cf["versao"]))
                        audit(c, "portal_entrada", "portal_liberacoes", lib["id"], **anon)
                        return redirect("/portal")
                    falha("CPF sem acesso liberado", mid)
                    ctx["msg"] = "O acesso não está liberado para este CPF. Fale com o secretário."; ctx["campo"] = "cpf"; status = 400
                else:   # alteração/correção: CPF + senha individual DESTE cadastro
                    s = c.execute("SELECT senha_hash,versao,falhas FROM portal_senhas WHERE membro_id=%s FOR UPDATE", (mid,)).fetchone() if mid else None
                    valida = bool(s and s["senha_hash"] and s["falhas"] < FALHAS_MAX)
                    confere = check_password_hash(s["senha_hash"] if valida else _HASH_FALSO, f.get("senha", "")[:128])
                    if valida and confere:
                        c.execute("UPDATE portal_senhas SET falhas=0 WHERE membro_id=%s", (mid,))
                        _abrir_sessao_portal(dict(t="alt", m=mid, cpf=cpf, r=s["versao"], v=cf["versao"]))
                        audit(c, "portal_entrada_com_senha", "membros", mid, **anon)
                        return redirect("/portal")
                    if valida:
                        c.execute("UPDATE portal_senhas SET falhas=falhas+1 WHERE membro_id=%s", (mid,))
                        if s["falhas"] + 1 >= FALHAS_MAX: audit(c, "portal_senha_individual_bloqueada", "membros", mid, resultado="negado", **anon)
                    falha("CPF ou senha individual não conferem", mid)
                    ctx["msg"] = "CPF ou senha não conferem. Se o problema continuar, peça uma nova senha ao secretário."; ctx["campo"] = "senha"; status = 400
    return render_template("membro.html", **ctx), status

@app.get("/membro/sair")
def membro_sair():
    session.pop("pm", None); return redirect("/membro")   # sai só do portal; a sessão do secretário (se houver) continua

# ---------------------------------------------------------------- AGENDA (semana, eventos, aniversariantes, Datashow)
DIAS_SEMANA = ["SEGUNDA-FEIRA", "TERÇA-FEIRA", "QUARTA-FEIRA", "QUINTA-FEIRA", "SEXTA-FEIRA", "SÁBADO", "DOMINGO"]

def segunda_da_semana(d):
    """Segunda-feira da semana de d (a semana vai de segunda a domingo)."""
    return d - timedelta(days=d.weekday())

def parse_hora(x):
    """'' / None -> None; 'HH:MM' válido -> time; qualquer outra coisa -> False."""
    if x in (None, ""): return None
    m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)(?::00)?", str(x).strip())
    return datetime.strptime(m.group(1) + ":" + m.group(2), "%H:%M").time() if m else False

def _titulo(d, erros):
    t = re.sub(r"\s+", " ", str(d.get("titulo") or "")).strip()
    if not t: erros.append("Informe a descrição.")
    elif len(t) > 200: erros.append("A descrição pode ter no máximo 200 caracteres.")
    return t

def validar_compromisso(d):
    """Compromisso = data + horário (opcional) + descrição. Devolve (valores, lista_de_erros)."""
    erros, v = [], {}
    v["data"] = parse_data(d.get("data"))
    if not v["data"]: erros.append("Informe uma data válida."); v["data"] = None
    v["hora"] = parse_hora(d.get("hora"))
    if v["hora"] is False: erros.append("Horário inválido. Use o formato HH:MM."); v["hora"] = None
    v["titulo"] = _titulo(d, erros)
    return v, erros

def validar_evento(d):
    """Evento = título + data de início + data final (opcional)."""
    erros, v = [], {}
    v["data_inicio"] = parse_data(d.get("data_inicio"))
    if not v["data_inicio"]: erros.append("Informe a data do evento."); v["data_inicio"] = None
    v["data_fim"] = parse_data(d.get("data_fim"))
    if v["data_fim"] is False: erros.append("Data final inválida."); v["data_fim"] = None
    elif v["data_fim"] and v["data_inicio"] and v["data_fim"] < v["data_inicio"]: erros.append("A data final não pode ser anterior à data inicial.")
    elif v["data_fim"] == v["data_inicio"]: v["data_fim"] = None
    v["titulo"] = _titulo(d, erros)
    v["tem_categoria"] = "categoria_id" in d          # quem não envia (cadastro rápido) não mexe na categoria existente
    v["categoria_id"] = _int(d.get("categoria_id"), 0) or None
    return v, erros

COLS_COMP = "c.id,c.data,to_char(c.hora,'HH24:MI') hora,c.titulo,c.congregacao_id,cg.nome congregacao"
FROM_COMP = "agenda_compromissos c LEFT JOIN congregacoes cg ON cg.id=c.congregacao_id"
SEM_CONG_MSG = "Você não tem acesso à congregação selecionada."

def _cong_param():
    """?cong= da requisição. Devolve (valor, resposta_de_erro). valor: None = todas as congregações liberadas ao usuário;
    0 = compromissos antigos, sem congregação (só administrador); n = a congregação n (se o usuário tiver acesso)."""
    raw = request.args.get("cong")
    if raw in (None, ""): return None, None
    n = _int(raw, None)
    if n is None or n < 0: return None, (jsonify(erro="Congregação inválida."), 400)
    if (n == 0 and not g.admin) or (n and not cong_ok(n)): return None, (jsonify(erro=SEM_CONG_MSG), 403)
    return n, None

def filtro_agenda(coluna, cong, w, p):
    """Restringe a consulta à congregação escolhida; sem escolha, às congregações liberadas ao usuário (admin: todas)."""
    if cong is None: filtro_cong(coluna, w, p)
    elif cong == 0: w.append(f"{coluna} IS NULL")
    else: w.append(f"{coluna} = %s"); p.append(cong)

def compromissos_entre(c, de, ate, cong=None):
    w, p = ["c.data BETWEEN %s AND %s"], [de, ate]; filtro_agenda("c.congregacao_id", cong, w, p)
    return c.execute("SELECT " + COLS_COMP + " FROM " + FROM_COMP + " WHERE " + " AND ".join(w) + " ORDER BY c.data, c.hora NULLS FIRST, lower(c.titulo), c.id", p).fetchall()

def validar_cong_compromisso(c, d, atual=None, tem_atual=False):
    """Congregação do compromisso (body 'congregacao_id'). Devolve (id|None, erro|None).
    Novo: obrigatória, ativa e liberada ao usuário. Edição: sem o campo, mantém a atual; compromisso antigo (sem congregação) só
    volta a ficar sem congregação se já estava assim."""
    if tem_atual and "congregacao_id" not in d: return atual, None
    n = _int(d.get("congregacao_id"), None) or None
    if n is None:
        return (None, None) if tem_atual and atual is None else (None, "Selecione a congregação.")
    if not cong_ok(n): return None, SEM_CONG_MSG
    if not c.execute("SELECT 1 FROM congregacoes WHERE id=%s AND (ativo OR id=%s)", (n, atual or 0)).fetchone(): return None, "Selecione uma congregação ativa."
    return n, None

COLS_EV = "e.id,e.data_inicio,e.data_fim,e.titulo,e.categoria_id,k.nome categoria,k.cor"

def eventos_desde(c, desde, ate=None):
    """Eventos que ainda não terminaram em 'desde' (e começam até 'ate', se informado)."""
    w, p = ["COALESCE(e.data_fim,e.data_inicio) >= %s"], [desde]
    if ate: w.append("e.data_inicio <= %s"); p.append(ate)
    return c.execute("SELECT " + COLS_EV + " FROM agenda_eventos e LEFT JOIN agenda_categorias k ON k.id=e.categoria_id WHERE " + " AND ".join(w) + " ORDER BY e.data_inicio, lower(e.titulo), e.id", p).fetchall()

def aniversariantes_semana(ini, cong=None):
    """Aniversariantes de segunda a domingo (respeita as congregações do usuário e a congregação escolhida). Devolve lista com a data do aniversário na semana."""
    fim = ini + timedelta(days=6)
    a = {"de": ini.isoformat(), "ate": fim.isoformat()}
    if cong: a["cong"] = cong
    rows, erro = consultar_aniversariantes(a)
    out = []
    for r in rows or []:
        for i in range(7):
            d = ini + timedelta(days=i)
            if (d.month, d.day) == (r["mes"], r["dia"]): break
        else:  # 29/02 em ano não bissexto: comemora em 28/02
            d = next((ini + timedelta(days=i) for i in range(7) if (ini + timedelta(days=i)).month == 2 and (ini + timedelta(days=i)).day == 28), ini)
        out.append(dict(id=r["id"], nome=r["nome"], congregacao=r["congregacao"], data=d, dia_semana=DIAS_SEMANA[d.weekday()]))
    out.sort(key=lambda r: (r["data"], r["nome"].lower()))
    return out

def montar_semana(c, ref, cong=None):
    """Agenda de segunda a domingo da semana de ref (da congregação escolhida ou de todas as liberadas), com o(s) evento(s) em destaque:
    'destaques' traz todos os marcados (vários por congregação); 'destaque' é o primeiro (com uma congregação só, é o dela)."""
    ini = segunda_da_semana(ref); fim = ini + timedelta(days=6)
    por_dia = {}
    for r in compromissos_entre(c, ini, fim, cong): por_dia.setdefault(r["data"], []).append(r)
    dias = [dict(data=ini + timedelta(days=i), nome=DIAS_SEMANA[i], compromissos=por_dia.get(ini + timedelta(days=i), [])) for i in range(7)]
    w, p = ["d.semana=%s"], [ini]; filtro_agenda("c.congregacao_id", cong, w, p)
    dqs = c.execute("SELECT " + COLS_COMP + " FROM agenda_destaques d JOIN agenda_compromissos c ON c.id=d.compromisso_id "
                    "LEFT JOIN congregacoes cg ON cg.id=c.congregacao_id WHERE " + " AND ".join(w) + " ORDER BY cg.nome NULLS FIRST, c.id", p).fetchall()
    nome = c.execute("SELECT id,nome FROM congregacoes WHERE id=%s", (cong,)).fetchone() if cong else None
    multi = len({r["congregacao_id"] for rs in por_dia.values() for r in rs} | {r["congregacao_id"] for r in dqs}) > 1
    return dict(inicio=ini, fim=fim, anterior=ini - timedelta(days=7), proxima=ini + timedelta(days=7), dias=dias,
                destaque=dqs[0] if dqs else None, destaques=dqs, congregacao=nome, multi=multi)

def _ref():
    """Data de referência da requisição (?data=); sem ela, hoje. Devolve (data, erro_response)."""
    if not request.args.get("data"): return date.today(), None
    d = parse_data(request.args.get("data"))
    return (None, (jsonify(erro="Data inválida."), 400)) if not d else (d, None)

MAX_DUPLICACOES = 60

def datas_duplicacao(ev_inicio, ev_fim, datas):
    """Para cada nova data inicial, devolve (inicio, fim) mantendo a duração do evento original. Ignora repetidas e a data original."""
    dur = (ev_fim - ev_inicio).days if ev_fim else 0
    vistos, out = set(), []
    for d in datas:
        if d == ev_inicio or d in vistos: continue
        vistos.add(d); out.append((d, d + timedelta(days=dur) if dur else None))
    return sorted(out)

@app.get("/api/agenda/categorias")
def agenda_categorias():
    with conn() as c:
        return jsonify(c.execute("SELECT id,slug,nome,cor,mostra_em_eventos FROM agenda_categorias ORDER BY ordem").fetchall())

@app.get("/api/agenda/anual")
def agenda_anual():
    """Tudo que o calendário do ano precisa: eventos que tocam o ano, compromissos do ano e categorias."""
    ano = _int(request.args.get("ano"), date.today().year)
    if not 2000 <= ano <= 2100: return jsonify(erro="Ano inválido."), 400
    cong, e = _cong_param()
    if e: return e
    de, ate = date(ano, 1, 1), date(ano, 12, 31)
    with conn() as c:
        ev = eventos_desde(c, de, ate)
        comp = compromissos_entre(c, de, ate, cong)
        cats = c.execute("SELECT id,slug,nome,cor FROM agenda_categorias ORDER BY ordem").fetchall()
    return jsonify(ano=ano, eventos=ev, compromissos=comp, categorias=cats)

@app.post("/api/agenda/eventos/<int:id>/duplicar")
def duplicar_evento(id):
    """Copia o evento para outras datas (cópias independentes; mantém a duração; datas que já têm o mesmo evento são ignoradas)."""
    b = request.get_json(silent=True) or {}
    lista = b.get("datas")
    if not isinstance(lista, list) or not lista: return jsonify(erros=[dict(msg="Escolha pelo menos uma data.")]), 400
    datas = [parse_data(x) for x in lista]
    if not all(datas): return jsonify(erros=[dict(msg="Há uma data inválida na lista.")]), 400
    with conn() as c:
        o = c.execute("SELECT data_inicio,data_fim,titulo,categoria_id FROM agenda_eventos WHERE id=%s", (id,)).fetchone()
        if not o: return jsonify(erro="Evento não encontrado."), 404
        novas = datas_duplicacao(o["data_inicio"], o["data_fim"], datas)
        if not novas: return jsonify(erros=[dict(msg="Nenhuma data nova para criar: escolha outras datas.")]), 400
        if len(novas) > MAX_DUPLICACOES: return jsonify(erros=[dict(msg=f"O máximo por vez é {MAX_DUPLICACOES} datas.")]), 400
        ja = {r["data_inicio"] for r in c.execute("SELECT data_inicio FROM agenda_eventos WHERE data_inicio=ANY(%s) AND lower(btrim(titulo))=lower(btrim(%s))", ([i for i, _ in novas], o["titulo"])).fetchall()}
        out = [dict(data=i, data_fim=f, status="ja_existe" if i in ja else "nova") for i, f in novas]
        sim = b.get("simular") is True
        if not sim:
            for i, f in novas:
                if i in ja: continue
                c.execute("INSERT INTO agenda_eventos(data_inicio,data_fim,titulo,categoria_id,criado_por) VALUES(%s,%s,%s,%s,%s) ON CONFLICT (data_inicio, lower(btrim(titulo))) DO NOTHING", (i, f, o["titulo"], o["categoria_id"], session["uid"]))
    n = sum(1 for x in out if x["status"] == "nova")
    return jsonify(criados=0 if sim else n, ignorados=len(out) - n, datas=out, simulacao=sim)

@app.get("/api/agenda/resumo")
def agenda_resumo():
    """Cartão da agenda no Dashboard. ?data= é o 'hoje' do navegador (evita diferença de fuso com o servidor)."""
    hoje, e = _ref()
    if e: return e
    cong, e = _cong_param()
    if e: return e
    ini = segunda_da_semana(hoje)
    with conn() as c:
        w = montar_semana(c, hoje, cong)
        hoje_l = next(d["compromissos"] for d in w["dias"] if d["data"] == hoje) if ini <= hoje <= ini + timedelta(days=6) else []
        wp, pp = ["c.data > %s"], [hoje]; filtro_agenda("c.congregacao_id", cong, wp, pp)
        prox = c.execute("SELECT " + COLS_COMP + " FROM " + FROM_COMP + " WHERE " + " AND ".join(wp) + " ORDER BY c.data, c.hora NULLS FIRST, lower(c.titulo), c.id LIMIT 5", pp).fetchall()
        ev = eventos_desde(c, hoje, hoje + timedelta(days=90))[:3]
    an = aniversariantes_semana(ini, cong)
    multi = w["multi"] or len({r["congregacao_id"] for r in prox}) > 1
    return jsonify(hoje=hoje, destaque=w["destaque"], destaques=w["destaques"], multi=multi, compromissos_hoje=hoje_l, proximos=prox, eventos=ev,
                   aniversariantes_semana=len(an), aniversariantes_hoje=[a["nome"] for a in an if a["data"] == hoje])

@app.get("/api/agenda/semana")
def agenda_semana():
    ref, e = _ref()
    if e: return e
    cong, e = _cong_param()
    if e: return e
    with conn() as c: return jsonify(montar_semana(c, ref, cong))

@app.get("/api/agenda/aniversariantes")
def agenda_aniversariantes():
    ref, e = _ref()
    if e: return e
    cong, e = _cong_param()
    if e: return e
    ini = segunda_da_semana(ref)
    return jsonify(inicio=ini, fim=ini + timedelta(days=6), rows=aniversariantes_semana(ini, cong))

@app.get("/api/agenda/eventos")
def agenda_eventos():
    ref, e = _ref()
    if e: return e
    with conn() as c: return jsonify(eventos_desde(c, segunda_da_semana(ref)))

@app.get("/api/agenda/datashow")
def agenda_datashow():
    """Tudo que o Datashow precisa em uma chamada: 7 dias, destaque, eventos e aniversariantes."""
    ref, e = _ref()
    if e: return e
    cong, e = _cong_param()
    if e: return e
    with conn() as c:
        w = montar_semana(c, ref, cong)
        w["eventos"] = eventos_desde(c, w["inicio"], w["inicio"] + timedelta(days=90))
    w["aniversariantes"] = aniversariantes_semana(w["inicio"], cong)
    return jsonify(w)

@app.get("/datashow")
def datashow():
    return render_template("datashow.html", csrf=csrf())

@app.post("/api/agenda/compromissos")
@app.put("/api/agenda/compromissos/<int:id>")
def salvar_compromisso(id=None):
    b = request.get_json(silent=True) or {}
    v, erros = validar_compromisso(b)
    if erros: return jsonify(erros=[dict(msg=m) for m in erros]), 400
    try:
        with conn() as c:
            atual, tem = None, False
            if id:  # só mexe em compromisso de congregação liberada ao usuário (os antigos, sem congregação, só o administrador)
                o = c.execute("SELECT congregacao_id FROM agenda_compromissos WHERE id=%s FOR UPDATE", (id,)).fetchone()
                if not o or not cong_ok(o["congregacao_id"]): return jsonify(erro="Compromisso não encontrado."), 404
                atual, tem = o["congregacao_id"], True
            v["congregacao_id"], erro = validar_cong_compromisso(c, b, atual, tem)
            if erro: return jsonify(erros=[dict(msg=erro)]), 403 if erro == SEM_CONG_MSG else 400
            if id:
                c.execute("UPDATE agenda_compromissos SET data=%s,hora=%s,titulo=%s,congregacao_id=%s,atualizado_em=now() WHERE id=%s", (v["data"], v["hora"], v["titulo"], v["congregacao_id"], id))
                if v["congregacao_id"] != atual:  # mudou de congregação: o destaque da semana não acompanha
                    c.execute("DELETE FROM agenda_destaques WHERE compromisso_id=%s", (id,))
            else:
                id = c.execute("INSERT INTO agenda_compromissos(data,hora,titulo,congregacao_id,criado_por) VALUES(%s,%s,%s,%s,%s) RETURNING id", (v["data"], v["hora"], v["titulo"], v["congregacao_id"], session["uid"])).fetchone()["id"]
                return jsonify(id=id), 201
    except psycopg.errors.UniqueViolation:
        return jsonify(erros=[dict(msg="Já existe um compromisso com esta data, horário e descrição.")]), 409
    return jsonify(id=id)

@app.delete("/api/agenda/compromissos/<int:id>")
def excluir_compromisso(id):
    with conn() as c:  # o destaque que apontava para ele some junto (ON DELETE CASCADE)
        o = c.execute("SELECT congregacao_id FROM agenda_compromissos WHERE id=%s", (id,)).fetchone()
        if not o or not cong_ok(o["congregacao_id"]): return jsonify(erro="Compromisso não encontrado."), 404
        c.execute("DELETE FROM agenda_compromissos WHERE id=%s", (id,))
    return jsonify(ok=True)

MAX_REPETICOES = 200

def datas_repeticao(origem, dias, semanas):
    """Datas (sem a da origem) em que o compromisso será repetido: para cada uma das 'semanas' semanas, a partir da
    semana da origem, os dias escolhidos (0 = segunda ... 6 = domingo)."""
    ini = segunda_da_semana(origem)
    return [d for w in range(semanas) for i in sorted(set(dias)) for d in [ini + timedelta(days=7 * w + i)] if d != origem]

def validar_repeticao(d):
    erros = []
    dias = d.get("dias")
    if not isinstance(dias, list) or not dias or not all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 6 for x in dias): erros.append("Escolha pelo menos um dia da semana."); dias = []
    semanas = _int(d.get("semanas"), 1)
    if not 1 <= semanas <= 52: erros.append("O número de semanas deve ser de 1 a 52."); semanas = 1
    return sorted(set(dias)), semanas, erros

@app.post("/api/agenda/compromissos/<int:id>/repetir")
def repetir_compromisso(id):
    """Copia o compromisso para outros dias (cópias independentes: editar ou excluir uma não afeta as outras).
    Com simular=true só mostra o que seria criado. Datas que já têm o mesmo compromisso (mesmo horário e descrição) são ignoradas."""
    b = request.get_json(silent=True) or {}
    dias, semanas, erros = validar_repeticao(b)
    if erros: return jsonify(erros=[dict(msg=m) for m in erros]), 400
    with conn() as c:
        o = c.execute("SELECT data,hora,titulo,congregacao_id FROM agenda_compromissos WHERE id=%s", (id,)).fetchone()
        if not o or not cong_ok(o["congregacao_id"]): return jsonify(erro="Compromisso não encontrado."), 404
        datas = datas_repeticao(o["data"], dias, semanas)
        if not datas: return jsonify(erros=[dict(msg="Nenhuma data nova para criar: escolha outros dias.")]), 400
        if len(datas) > MAX_REPETICOES: return jsonify(erros=[dict(msg=f"Isso criaria {len(datas)} compromissos; o máximo por vez é {MAX_REPETICOES}.")]), 400
        ja = {r["data"] for r in c.execute("SELECT data FROM agenda_compromissos WHERE data=ANY(%s) AND COALESCE(hora,'00:00'::time)=COALESCE(%s,'00:00'::time) AND lower(btrim(titulo))=lower(btrim(%s)) AND congregacao_id IS NOT DISTINCT FROM %s", (datas, o["hora"], o["titulo"], o["congregacao_id"])).fetchall()}
        out = [dict(data=d, nome=DIAS_SEMANA[d.weekday()], status="ja_existe" if d in ja else "nova") for d in datas]
        novas = [x["data"] for x in out if x["status"] == "nova"]
        if b.get("simular") is not True:
            for d in novas:
                c.execute("INSERT INTO agenda_compromissos(data,hora,titulo,congregacao_id,criado_por) VALUES(%s,%s,%s,%s,%s) "
                          "ON CONFLICT (COALESCE(congregacao_id,0), data, COALESCE(hora,'00:00'::time), lower(btrim(titulo))) DO NOTHING", (d, o["hora"], o["titulo"], o["congregacao_id"], session["uid"]))
    return jsonify(criados=0 if b.get("simular") is True else len(novas), ignorados=len(out) - len(novas), datas=out, simulacao=b.get("simular") is True)

@app.post("/api/agenda/eventos")
@app.put("/api/agenda/eventos/<int:id>")
def salvar_evento(id=None):
    v, erros = validar_evento(request.get_json(silent=True) or {})
    if erros: return jsonify(erros=[dict(msg=m) for m in erros]), 400
    try:
        with conn() as c:
            if v["categoria_id"] and not c.execute("SELECT 1 FROM agenda_categorias WHERE id=%s", (v["categoria_id"],)).fetchone():
                return jsonify(erros=[dict(msg="Categoria inválida.")]), 400
            if id:
                if not c.execute("UPDATE agenda_eventos SET data_inicio=%s,data_fim=%s,titulo=%s,categoria_id=CASE WHEN %s THEN %s ELSE categoria_id END WHERE id=%s",
                                 (v["data_inicio"], v["data_fim"], v["titulo"], v["tem_categoria"], v["categoria_id"], id)).rowcount:
                    return jsonify(erro="Evento não encontrado."), 404
            else:
                id = c.execute("INSERT INTO agenda_eventos(data_inicio,data_fim,titulo,categoria_id,criado_por) VALUES(%s,%s,%s,%s,%s) RETURNING id", (v["data_inicio"], v["data_fim"], v["titulo"], v["categoria_id"], session["uid"])).fetchone()["id"]
                return jsonify(id=id), 201
    except psycopg.errors.UniqueViolation:
        return jsonify(erros=[dict(msg="Já existe um evento com esta data e descrição.")]), 409
    return jsonify(id=id)

@app.delete("/api/agenda/eventos/<int:id>")
def excluir_evento(id):
    with conn() as c:
        if not c.execute("DELETE FROM agenda_eventos WHERE id=%s", (id,)).rowcount: return jsonify(erro="Evento não encontrado."), 404
    return jsonify(ok=True)

@app.put("/api/agenda/destaque")
def definir_destaque():
    """Vários destaques por semana/congregação. {semana, compromisso_id} destaca; {semana, compromisso_id, destacar:false} remove SÓ esse;
    {semana, congregacao_id} sem compromisso_id continua limpando todos os destaques da semana dessa congregação."""
    d = request.get_json(silent=True) or {}
    sem = parse_data(d.get("semana"))
    if not sem: return jsonify(erro="Semana inválida."), 400
    sem = segunda_da_semana(sem); cid = _int(d.get("compromisso_id"), 0)
    with conn() as c:
        if not cid:  # sem compromisso = remove o destaque da semana DESSA congregação (informada em congregacao_id; 0/vazio = compromissos antigos, só administrador)
            cg = _int(d.get("congregacao_id"), 0) or None
            if "congregacao_id" not in d: return jsonify(erro="Informe a congregação."), 400
            if not cong_ok(cg): return jsonify(erro=SEM_CONG_MSG), 403
            c.execute("DELETE FROM agenda_destaques WHERE semana=%s AND congregacao_id IS NOT DISTINCT FROM %s", (sem, cg)); return jsonify(ok=True)
        r = c.execute("SELECT data,congregacao_id FROM agenda_compromissos WHERE id=%s", (cid,)).fetchone()
        if not r or not cong_ok(r["congregacao_id"]): return jsonify(erro="Compromisso não encontrado."), 404
        if segunda_da_semana(r["data"]) != sem: return jsonify(erro="O evento em destaque precisa ser um compromisso desta semana."), 400
        if d.get("destacar") is False:  # remove somente o destaque deste compromisso
            c.execute("DELETE FROM agenda_destaques WHERE semana=%s AND compromisso_id=%s", (sem, cid)); return jsonify(ok=True)
        c.execute("INSERT INTO agenda_destaques(semana,compromisso_id,congregacao_id,definido_por) VALUES(%s,%s,%s,%s) "
                  "ON CONFLICT(semana, compromisso_id) DO NOTHING", (sem, cid, r["congregacao_id"], session["uid"]))
    return jsonify(ok=True)

def trocar_senha():
    """Troca, no servidor, a senha da conta de suporte técnico que já existe."""
    from getpass import getpass
    pw = getpass("Nova senha da conta de suporte técnico (mín. 8 caracteres, com letras e números): ")
    if erro_senha(pw, LOGIN) or pw != getpass("Repita a senha: "): sys.exit((erro_senha(pw, LOGIN) or "As senhas não conferem.") + " Nada foi alterado.")
    with conn() as c:   # trocar a senha NÃO desbloqueia a conta (para isso: python app.py desbloquear <login>)
        u = conta_suporte(c)
        if u:
            c.execute("UPDATE usuarios SET senha_hash=%s,updated_at=now() WHERE id=%s", (generate_password_hash(pw), u["id"]))
            audit(c, "senha_alterada_servidor", "usuarios", u["login"], motivo="Comando técnico no servidor", usuario_id=None, usuario_nome="Procedimento técnico (servidor)", perfil="servidor")
    print("Senha da conta de suporte alterada." if u else "Conta de suporte não encontrada. Confira o SUPORTE_LOGIN. Nada foi alterado.")

# ---------------------------------------------------------------- BACKUP, RESTAURAÇÃO E INTEGRIDADE (linha de comando)
# O backup é feito NO SERVIDOR/computador da instituição (nunca por download pelo navegador: ele contém todos os dados e os hashes de senha).
BACKUP_DIR = os.environ.get("BACKUP_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "copias_banco")

def pg_env(url):
    """Converte a URL do banco em variáveis PG*: a senha não aparece na lista de processos do sistema."""
    d = psycopg.conninfo.conninfo_to_dict(url)
    m = dict(host="PGHOST", port="PGPORT", dbname="PGDATABASE", user="PGUSER", password="PGPASSWORD", sslmode="PGSSLMODE")
    env = dict(os.environ)
    for k, v in m.items():
        if d.get(k): env[v] = str(d[k])
    return env, d.get("dbname")

def _sha256_arquivo(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""): h.update(b)
    return h.hexdigest()

def _ferramenta(nome):
    exe = os.environ.get(nome.upper()) or shutil.which(nome)
    if not exe: sys.exit(f"Ferramenta '{nome}' não encontrada. Instale o cliente do PostgreSQL ou defina {nome.upper()} no .env com o caminho completo.")
    return exe

def _reg_backup(tipo, resultado, arquivo=None, tamanho=None, sha=None, detalhes=None):
    with conn() as c:
        c.execute("INSERT INTO backups_registro(tipo,arquivo,tamanho_bytes,sha256,resultado,detalhes,executado_por) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                  (tipo, arquivo, tamanho, sha, resultado, (detalhes or "")[:2000] or None, "linha de comando (servidor)"))

def backup_cli():
    """Cópia completa do banco (inclui fotos e todo o histórico), com SHA-256, permissão restrita e registro. Não apaga cópias antigas."""
    pg_dump = _ferramenta("pg_dump")
    os.makedirs(BACKUP_DIR, mode=0o700, exist_ok=True)
    env, nome = pg_env(os.environ.get("DATABASE_URL_DIRECT") or DB)
    arq = os.path.join(BACKUP_DIR, f"secretaria_{datetime.now():%Y%m%d_%H%M%S}.dump")
    r = subprocess.run([pg_dump, "--format=custom", "--no-owner", "--file", arq], env=env, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(arq):
        _reg_backup("backup", "falha", detalhes=(r.stderr or "pg_dump falhou")[:500]); sys.exit("Backup FALHOU: " + (r.stderr or "").strip()[:300])
    try: os.chmod(arq, 0o600)
    except OSError: pass
    sha, tam = _sha256_arquivo(arq), os.path.getsize(arq)
    with open(arq + ".sha256", "w") as f: f.write(f"{sha}  {os.path.basename(arq)}\n")
    _reg_backup("backup", "sucesso", os.path.basename(arq), tam, sha)
    print(f"Backup criado: {arq}\nTamanho: {tam} bytes | SHA-256: {sha}\nGuarde uma cópia FORA deste computador, em local protegido (disco criptografado). Teste a restauração: python app.py testar-restauracao \"{arq}\"")

def verificar_backup_cli(arq):
    """Confere se o arquivo não foi alterado (SHA-256 gravado no backup) e se é legível pelo pg_restore."""
    if not arq or not os.path.exists(arq): sys.exit("Uso: python app.py verificar-backup <arquivo.dump>")
    esperado = None
    if os.path.exists(arq + ".sha256"): esperado = open(arq + ".sha256").read().split()[0]
    sha, tam = _sha256_arquivo(arq), os.path.getsize(arq)
    lista = subprocess.run([_ferramenta("pg_restore"), "--list", arq], capture_output=True, text=True)
    ok = bool(esperado) and esperado == sha and lista.returncode == 0
    det = "íntegro" if ok else ("sem arquivo .sha256 de referência" if not esperado else "SHA-256 diferente do registrado (arquivo alterado ou corrompido)" if esperado != sha else "pg_restore não conseguiu ler o arquivo")
    _reg_backup("verificacao", "sucesso" if ok else "falha", os.path.basename(arq), tam, sha, det)
    print(("OK: " if ok else "FALHA: ") + det); return ok

TABELAS_TESTE = ("membros", "usuarios", "auditoria", "historico_membro", "membro_foto", "portal_fichas", "lgpd_solicitacoes", "lgpd_incidentes", "ocorrencias")

def testar_restauracao_cli(arq):
    """Restaura o backup em um banco SEPARADO de teste (nome termina em _restore_test; nunca o de produção) e confere o resultado."""
    if not arq or not os.path.exists(arq): sys.exit("Uso: python app.py testar-restauracao <arquivo.dump>")
    url = os.environ.get("RESTORE_TEST_DATABASE_URL", "")
    env, nome = pg_env(url) if url else ({}, None)
    if not nome or not nome.endswith("_restore_test"): sys.exit("Defina RESTORE_TEST_DATABASE_URL no .env apontando para um banco separado cujo nome termine em _restore_test (ex.: secretaria_restore_test).")
    if nome == psycopg.conninfo.conninfo_to_dict(DB).get("dbname"): sys.exit("O banco de teste não pode ser o de produção.")
    pg_restore = _ferramenta("pg_restore"); det, ok = [], False
    try:
        with psycopg.connect(url, autocommit=True) as t: t.execute("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public")
        r = subprocess.run([pg_restore, "--no-owner", "--exit-on-error", "--dbname", nome, arq], env=env, capture_output=True, text=True)
        if r.returncode != 0: det.append("pg_restore falhou: " + (r.stderr or "").strip()[:300])
        else:
            with psycopg.connect(url, row_factory=dict_row) as t:
                cont = {tb: t.execute(f"SELECT count(*) n FROM {tb}").fetchone()["n"] for tb in TABELAS_TESTE}
                gat = t.execute("SELECT count(*) n FROM pg_trigger WHERE tgname ~ '^tg_.*_(sem_exclusao|imutavel)$'").fetchone()["n"]
                mig = t.execute("SELECT count(*) n FROM schema_migrations").fetchone()["n"]
                ruim = t.execute("SELECT count(*) n FROM membro_foto WHERE sha256 IS DISTINCT FROM encode(sha256(imagem),'hex')").fetchone()["n"]
            det.append("registros: " + ", ".join(f"{k}={v}" for k, v in cont.items())); det.append(f"gatilhos de proteção: {gat}; migrations: {mig}; fotos com hash divergente: {ruim}")
            ok = cont["usuarios"] > 0 and gat >= 8 and ruim == 0
            if not ok: det.append("conferência reprovada (sem usuários, gatilhos de proteção ausentes ou foto alterada)")
    except Exception as e: det.append("erro: " + str(e).splitlines()[0][:300])
    _reg_backup("teste_restauracao", "sucesso" if ok else "falha", os.path.basename(arq), os.path.getsize(arq), _sha256_arquivo(arq), " | ".join(det))
    print(("RESTAURAÇÃO TESTADA COM SUCESSO\n" if ok else "RESTAURAÇÃO FALHOU\n") + "\n".join(det)); return ok

def verificar_integridade_cli():
    """Recalcula o SHA-256 da foto atual de cada membro e compara com o valor gravado quando ela foi salva."""
    with conn() as c:
        ruins = [f"foto do membro {r['membro_id']}" for r in c.execute("SELECT membro_id FROM membro_foto WHERE sha256 IS DISTINCT FROM encode(sha256(imagem),'hex')")]
        n = c.execute("SELECT count(*) n FROM membro_foto").fetchone()["n"]
    _reg_backup("verificacao_integridade", "falha" if ruins else "sucesso", detalhes=f"{n} arquivo(s) conferido(s)" + (("; ALTERADOS: " + ", ".join(ruins)) if ruins else ""))
    print(f"{n} arquivo(s) conferido(s). " + ("ATENÇÃO, alterados: " + ", ".join(ruins) if ruins else "Todos íntegros.")); return not ruins

def desbloquear_cli(login):
    """Recuperação excepcional (a única conta administradora bloqueada). Exige acesso ao servidor e à DATABASE_URL; fica na auditoria."""
    if not login: sys.exit("Uso: python app.py desbloquear <login>")
    if input(f"Digite o login '{login}' novamente para confirmar: ").strip() != login: sys.exit("Confirmação diferente. Nada foi alterado.")
    motivo = input("Motivo da recuperação (obrigatório): ").strip()
    if len(motivo) < 5: sys.exit("Informe o motivo. Nada foi alterado.")
    with conn() as c:
        r = c.execute("UPDATE usuarios SET bloqueado=false,falhas_login=0,desbloqueado_em=now(),desbloqueado_por=NULL,desbloqueado_por_nome=%s,updated_at=now() "
                      "WHERE login=%s AND bloqueado RETURNING id,nome,perfil", ("Recuperação técnica (servidor)", login)).fetchone()
        if not r: sys.exit("Conta não encontrada ou não está bloqueada. Nada foi alterado.")
        audit(c, "desbloqueio_tecnico", "usuarios", r["id"], motivo=motivo, usuario_id=None, usuario_nome="Recuperação técnica (servidor)", perfil="servidor",
              depois=dict(login=login, perfil=r["perfil"]))
    print(f"Conta '{login}' desbloqueada e registrada na auditoria. Se foi um ataque, troque a senha: python app.py senha")

def pendentes():
    with conn() as c:
        ok = c.execute("SELECT to_regclass('schema_migrations') t").fetchone()["t"]
        feitas = {r["arquivo"] for r in c.execute("SELECT arquivo FROM schema_migrations")} if ok else set()
        ext = {r["name"] for r in c.execute("SELECT name FROM pg_available_extensions WHERE name IN ('unaccent','pg_trgm')")}
    todas = [os.path.basename(f) for f in sorted(glob.glob(os.path.join(BASE, "migrations", "*.sql")))]
    return [m for m in todas if m not in feitas], ext

def diagnosticar_suporte_cli():
    """Só LEITURA: mostra por que o login do suporte pode estar falhando. Nunca exibe a senha nem o hash."""
    with conn() as c:
        c.execute("SET TRANSACTION READ ONLY")
        if not c.execute("SELECT to_regclass('usuarios') t").fetchone()["t"]:
            print("O banco ainda não tem as tabelas: a instalação não foi concluída. Execute: python app.py migrate"); return False
        u = c.execute("SELECT * FROM usuarios WHERE login=%s", (LOGIN,)).fetchone()
    if not u:
        print(f"A conta '{LOGIN}' NÃO existe neste banco. Ela é criada por: python app.py migrate"); return False
    print(f"Conta '{LOGIN}' existe. Ativa: {'sim' if u['ativo'] else 'não'}. Bloqueada: {'sim' if u['bloqueado'] else 'não'}.")
    pw = os.environ.get("SUPORTE_PASSWORD", "").strip()
    if not pw:
        print("SUPORTE_PASSWORD não está definida aqui; a senha não foi conferida."); return False
    ok = check_password_hash(u["senha_hash"], pw)
    print("SUPORTE_PASSWORD confere com a senha gravada." if ok else
          "SUPORTE_PASSWORD NÃO confere com a senha gravada. A variável só vale na criação da conta; para definir outra senha: python app.py senha")
    if len(pw) > 1 and pw[0] == pw[-1] and pw[0] in "\"'": print("Atenção: o valor começa e termina com aspas, que fazem parte da senha.")
    return ok

def verificar_fotos_cli():
    """Só LEITURA: mostra o que a migration 026 (fotos sem histórico) descartará e se há algum impedimento. Rode antes de migrar."""
    with conn() as c:
        c.read_only = True
        ja = c.execute("SELECT to_regclass('membro_foto_versoes') t").fetchone()["t"] is None
        ref = "'\\x0052323a313a'::bytea"   # prefixo das antigas referências a armazenamento externo
        atual = c.execute("SELECT count(*) n, coalesce(sum(tamanho),0) b FROM membro_foto").fetchone()
        r_at = c.execute(f"SELECT count(*) n FROM membro_foto WHERE substring(imagem from 1 for 6) = {ref}").fetchone()["n"]
        r_pe = c.execute(f"SELECT count(*) n FROM portal_fichas WHERE situacao='pendente' AND foto IS NOT NULL AND substring(foto from 1 for 6) = {ref}").fetchone()["n"]
        pend = c.execute("SELECT count(*) n FROM portal_fichas WHERE situacao='pendente' AND foto IS NOT NULL").fetchone()["n"]
        dec = c.execute("SELECT count(*) n, coalesce(sum(length(foto)),0) b FROM portal_fichas WHERE situacao<>'pendente' AND foto IS NOT NULL").fetchone()
        ver = None if ja else c.execute("SELECT count(*) n, count(DISTINCT membro_id) m, coalesce(sum(tamanho),0) b FROM membro_foto_versoes").fetchone()
    mb = lambda b: f"{b / 1048576:.2f} MB"
    print("== Fotos: o que será MANTIDO ==")
    print(f"Foto atual de membros: {atual['n']} ({mb(atual['b'])}) | fichas pendentes com foto: {pend}")
    print("== O que a migration 026 vai DESCARTAR (definitivamente) ==")
    print("Versões antigas de fotos de membros: " + ("tabela já removida (migration já aplicada)" if ja else f"{ver['n']} versão(ões) de {ver['m']} membro(s) ({mb(ver['b'])})"))
    print(f"Imagens de fichas do Portal já decididas (aprovadas/recusadas/substituídas): {dec['n']} ({mb(dec['b'])}). O texto, a decisão e a justificativa das fichas ficam.")
    if r_at + r_pe:
        print(f"IMPEDIMENTO: {r_at} foto(s) atual(is) e {r_pe} de ficha pendente estão como referência a armazenamento externo. NÃO aplique a migration até trazê-las de volta ao banco.")
        return False
    print("Nenhum impedimento. Faça e verifique o backup e então rode: python app.py migrate --confirmar-descarte-fotos" if (ver and ver["n"]) or dec["n"] else "Nada a descartar: python app.py migrate")
    return True

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    try:
        if cmd == "verificar-fotos": sys.exit(0 if verificar_fotos_cli() else 1)
        elif cmd in ("migrar-fotos", "verificar-r2"): sys.exit("Comando removido: as fotos ficam somente no banco (PostgreSQL/Neon); não há mais armazenamento externo.")
        elif cmd == "migrate":
            try: init_db(confirmar_descarte_fotos="--confirmar-descarte-fotos" in sys.argv)
            except psycopg.errors.RaiseException as e: sys.exit("Migration interrompida (nada foi alterado):\n" + (e.diag.message_primary or str(e)))
            print("Migrations aplicadas.")
        elif cmd == "diagnosticar-suporte": sys.exit(0 if diagnosticar_suporte_cli() else 1)
        elif cmd == "senha":
            trocar_senha()
        elif cmd == "desbloquear":
            desbloquear_cli(sys.argv[2] if len(sys.argv) > 2 else "")
        elif cmd == "backup": backup_cli()
        elif cmd == "verificar-backup": sys.exit(0 if verificar_backup_cli(sys.argv[2] if len(sys.argv) > 2 else "") else 1)
        elif cmd == "testar-restauracao": sys.exit(0 if testar_restauracao_cli(sys.argv[2] if len(sys.argv) > 2 else "") else 1)
        elif cmd == "verificar-integridade": sys.exit(0 if verificar_integridade_cli() else 1)
        elif cmd not in ("run", "check"): sys.exit(f"Comando desconhecido: {cmd}")
        else:
            pend, ext = pendentes()
            falta = {"unaccent", "pg_trgm"} - ext
            if falta: sys.exit("Extensões ausentes no servidor PostgreSQL: " + ", ".join(sorted(falta)))
            if pend: sys.exit("Migrations pendentes: " + ", ".join(pend) + "\nExecute: python app.py migrate")
            with conn() as c: existe = conta_suporte(c)
            if not existe: sys.exit(f"A conta '{LOGIN}' não existe neste banco.\nExecute: python app.py migrate")
            if cmd == "check": print("Conexão, extensões, migrations e conta de suporte OK.")
            else:
                app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)), debug=False)
    except psycopg.OperationalError as e:
        sys.exit("Não foi possível conectar ao PostgreSQL. Verifique o serviço e a DATABASE_URL no .env.\nDetalhe: " + str(e).splitlines()[0])
