"""Testes de integração da Fase 1: NÚMERO DE IDENTIFICAÇÃO DA IGREJA no cadastro de membros.
Cobre: cadastro administrativo com número manual, cadastro pelo Portal do Membro (chega sem número), aprovação com número manual
e com numeração automática, edição de número já atribuído, duplicidade, geração simultânea, zeros à esquerda, permissões,
auditoria e preservação dos dados na migration 024.
NÃO importa o atalho _numid_teste: aqui a obrigatoriedade do número vale de verdade.
Usa TEST_DATABASE_URL: banco SEPARADO cujo nome termina em _test (é zerado a cada execução). Não cobre JavaScript/layout no navegador."""
import glob, os, re, sys, threading
from dotenv import load_dotenv
load_dotenv()
url = os.environ.get("TEST_DATABASE_URL", "")
if not url or not url.split("?")[0].rstrip("/").endswith("_test"):
    sys.exit("Defina TEST_DATABASE_URL apontando para um banco separado cujo nome termine em _test (ex.: secretaria_test).")
os.environ["DATABASE_URL"] = url; os.environ.pop("DATABASE_URL_DIRECT", None)
os.environ.update(SECRET_KEY="chave-de-teste", ADMIN_PASSWORD="senha-de-teste-123", ADMIN_LOGIN="admin", DEV_SEM_LOGIN="0")
import psycopg
import app as A

res = []
def t(nome, cond): res.append(bool(cond)); print(("OK   " if cond else "FALHA"), nome)
def db(sql, p=()):
    with psycopg.connect(url) as c: return c.execute(sql, p or None).fetchall()
def bloqueado(sql, p=()):
    try:
        with psycopg.connect(url) as c: c.execute(sql, p)
        return False
    except psycopg.Error: return True
def tok(client):
    with client.session_transaction() as s: return s.get("csrf", "")
def call(client, path, body=None, m=None):
    r = client.open(path, method=m or ("POST" if body is not None else "GET"), json=body, headers={"X-CSRF-Token": tok(client)})
    return r.status_code, (r.get_json(silent=True) or {}) if r.is_json else {}
def entrar(login, senha):
    c = A.app.test_client(); c.get("/login"); c.post("/login", data={"login": login, "senha": senha, "csrf": tok(c)}); c.get("/"); return c
def msgs(j): return " | ".join(x.get("msg", "") for x in j.get("erros", [])) + (j.get("erro") or "")

# ---------- 0. migration 024 preserva os dados existentes (banco montado só até a 023, com cadastros "antigos")
with psycopg.connect(url) as c:
    c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    c.execute("CREATE TABLE schema_migrations(arquivo text PRIMARY KEY)")
    for f in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations", "*.sql"))):
        n = os.path.basename(f)
        if n < "024":
            c.execute(open(f, encoding="utf-8").read()); c.execute("INSERT INTO schema_migrations VALUES(%s)", (n,))
    c.execute("INSERT INTO membros(nome,nome_busca) VALUES('Antigo Um','antigo um'),('Antigo Dois','antigo dois')")
ids_antes = db("SELECT id,nome,created_at FROM membros ORDER BY id")
A.init_db()
t("migration 024 aplicada e registrada", db("SELECT count(*) FROM schema_migrations WHERE arquivo='024_identificacao_igreja.sql'")[0][0] == 1)
t("migration 024 preserva os cadastros antigos (mesmos ids, nomes e datas)", db("SELECT id,nome,created_at FROM membros ORDER BY id") == ids_antes)
t("cadastros antigos ficam SEM número (nenhum número atribuído automaticamente)", db("SELECT count(*) FROM membros WHERE numero_identificacao IS NOT NULL")[0][0] == 0)
t("coluna é TEXTO (preserva zeros à esquerda)", db("SELECT data_type FROM information_schema.columns WHERE table_name='membros' AND column_name='numero_identificacao'")[0][0] == "text")
A.init_db()
t("rodar migrate de novo é seguro (idempotente)", db("SELECT count(*) FROM membros")[0][0] == 2)

adm = entrar("admin", "senha-de-teste-123")
def cong(n): call(adm, "/api/congregacoes", {"nome": n}); return [x for x in call(adm, "/api/congregacoes")[1] if x["nome"] == n][0]["id"]
mz, ct = cong("Matriz"), cong("Centro")
BASE = dict(data_nascimento="1990-05-01", sexo="Masculino", estado_civil="Solteiro(a)", sem_cpf=True, cep="28680-000", logradouro="Rua A", numero="1",
            complemento="Casa", bairro="Centro", cidade="Cachoeiras de Macacu", uf="RJ", congregacao_id=mz, status="Ativo", status_membresia="Membro")
def F(**k): d = dict(BASE); d.update(k); return d
def novo(cl=None, **k): return call(cl or adm, "/api/membros", F(**k))
def num(mid): return db("SELECT numero_identificacao FROM membros WHERE id=%s", (mid,))[0][0]
def aud(op): return db("SELECT usuario_nome,perfil,antes,depois,resultado,created_at FROM auditoria WHERE operacao=%s ORDER BY id", (op,))

# ---------- 0b. banco sem nenhum número: a sequência começa em 0001
s, j = call(adm, "/api/membros/identificacao/proximo"); t("0. sem nenhum número cadastrado, a sugestão é 0001 (texto de 4 dígitos)", s == 200 and j.get("proximo") == "0001")
s, r = novo(nome="Primeira Automatica", numero_auto=True); mP1 = r.get("id")
t("0. primeiro cadastro automático recebe 0001", s == 201 and num(mP1) == "0001")
s, r = novo(nome="Segunda Automatica", numero_auto=True); t("0. segundo automático recebe 0002 (sequencial, 4 dígitos)", s == 201 and num(r["id"]) == "0002")
t("0. cadastros antigos sem número NÃO foram numerados sozinhos", db("SELECT count(*) FROM membros WHERE nome IN ('Antigo Um','Antigo Dois') AND numero_identificacao IS NOT NULL")[0][0] == 0)
db("INSERT INTO membros(nome,nome_busca) VALUES('Antigo Tres','antigo tres') RETURNING id"); mAU = db("SELECT id FROM membros WHERE nome='Antigo Tres'")[0][0]
s, j = call(adm, f"/api/membros/{mAU}", F(nome="Antigo Tres", telefone="(21) 98888-7777"), "PUT")
t("0. editar membro antigo sem número, sem informar número: salva (200) e continua sem número", s == 200 and db("SELECT numero_identificacao FROM membros WHERE nome='Antigo Tres'")[0][0] is None)
s, j = call(adm, f"/api/membros/{mAU}", F(nome="Antigo Tres", numero_identificacao="0002"), "PUT")
t("0. atribuir a membro antigo um número já usado: 409 (duplicidade validada)", s == 409 and db("SELECT numero_identificacao FROM membros WHERE nome='Antigo Tres'")[0][0] is None)
s, j = call(adm, f"/api/membros/{mAU}", F(nome="Antigo Tres", numero_identificacao="7"), "PUT")
t("0. atribuir '7' a membro antigo: grava '0007' (4 dígitos)", s == 200 and db("SELECT numero_identificacao FROM membros WHERE nome='Antigo Tres'")[0][0] == "0007")
s, j = novo(nome="Sete Duplicado", numero_identificacao="0007"); t("0. repetir 0007 em novo cadastro: 409", s == 409)

# ---------- 1. cadastro administrativo com número manual
s, r = novo(nome="Ana Zero", numero_identificacao="0120"); m0120 = r.get("id")
t("1. cadastro administrativo com número manual: 201", s == 201 and m0120)
t("1. zeros à esquerda preservados no banco e na API ('0120', texto)", num(m0120) == "0120" and call(adm, f"/api/membros/{m0120}")[1]["numero_identificacao"] == "0120")
t("1. o número não é o id interno do banco", num(m0120) != str(m0120))
s, r = novo(nome="Beto Alfa", numero_identificacao="A-12/B"); mA = r.get("id")
t("1. aceita padrão alfanumérico das fichas antigas ('A-12/B')", s == 201 and num(mA) == "A-12/B")
s, j = novo(nome="Sem Numero"); t("1. cadastro novo SEM número é recusado (obrigatório)", s == 400 and "obrigatório" in msgs(j) and not db("SELECT 1 FROM membros WHERE nome='Sem Numero'"))
s, j = novo(nome="Em Branco", numero_identificacao="   "); t("1. número só com espaços conta como vazio (400)", s == 400)
t("1. formato inválido recusado (espaço no meio, símbolo, 21 caracteres)", all(novo(nome="X", numero_identificacao=v)[0] == 400 for v in ("12 3", "12#3", "1" * 21)))
s, r = novo(nome="Espaços Nas Pontas", numero_identificacao="  0077  "); t("1. espaços das pontas são removidos, o resto não muda", s == 201 and num(r["id"]) == "0077")
t("1. criação registrada na auditoria (atribuída) com valor, responsável e data", any(a[3].get("numero_identificacao") == "0120" and a[0] == "Administrador" and a[5] for a in aud("membro_identificacao_atribuida")))

# ---------- 2. cadastro pelo Portal do Membro: chega SEM número, e o membro não escolhe o próprio
s, j = call(adm, "/api/config/portal-membro", {"ativo": True}, "PUT"); cod = j.get("codigo", "")
t("portal ativado para o teste", s == 200 and re.fullmatch(r"\d{8}", cod))
_ip = [0]
def portal_novo(nome, cpf9, extra=None):
    _ip[0] += 1; eb = {"REMOTE_ADDR": f"10.88.{_ip[0] // 250}.{_ip[0] % 250 + 1}"}
    c = A.app.test_client(); c.get("/membro", environ_base=eb)
    c.post("/membro", data={"codigo": cod, "cpf": "", "acao": "novo", "csrf": tok(c)}, environ_base=eb)
    d = [int(x) for x in cpf9]
    for k in (9, 10): d.append(sum(d[i] * (k + 1 - i) for i in range(k)) * 10 % 11 % 10)
    cp = "".join(map(str, d)); cp = f"{cp[:3]}.{cp[3:6]}.{cp[6:9]}-{cp[9:]}"
    corpo = dict(nome=nome, data_nascimento="2001-09-09", sexo="Masculino", estado_civil="Solteiro(a)", cpf=cp, sem_cpf=False, cep="23890-000", logradouro="Rua B", numero="5",
                 complemento="Ap 2", bairro="Centro", cidade="Seropédica", uf="RJ", data_conversao="2020-02-02", congregacao_id=mz); corpo.update(extra or {})
    s, j = call(c, "/api/portal/meu-cadastro", corpo, "PUT")
    return s, j, db("SELECT max(id) FROM portal_fichas WHERE tipo='novo_cadastro'")[0][0]
s, j, f1 = portal_novo("Carla Portal", "111444777", extra=dict(numero_identificacao="9999", numero_auto=True))
t("2. ficha do portal é enviada normalmente para análise (pendente)", s == 200 and j.get("pendente") is True)
t("2. o membro NÃO escolhe o número: nada de número na ficha, mesmo tentando enviar", "numero_identificacao" not in db("SELECT dados FROM portal_fichas WHERE id=%s", (f1,))[0][0] and "numero_auto" not in db("SELECT dados FROM portal_fichas WHERE id=%s", (f1,))[0][0])
t("2. o cadastro oficial ainda não existe e o número 9999 não foi usado", not db("SELECT 1 FROM membros WHERE nome='Carla Portal'") and not db("SELECT 1 FROM membros WHERE numero_identificacao='9999'"))
def form(fid, **extra):
    det = call(adm, f"/api/portal/fichas/{fid}")[1]
    return {**det["dados"], "status": "Ativo", "status_membresia": "Membro", **extra}
apr = lambda fid, **extra: call(adm, f"/api/portal/fichas/{fid}/aprovar", form(fid, **extra))

# ---------- 3. aprovação com atribuição manual (número obrigatório antes da efetivação)
s, j = apr(f1); t("3. aprovar cadastro NOVO sem número: 400 (obrigatório) e a ficha segue pendente", s == 400 and "obrigatório" in msgs(j) and db("SELECT situacao FROM portal_fichas WHERE id=%s", (f1,))[0][0] == "pendente" and not db("SELECT 1 FROM membros WHERE nome='Carla Portal'"))
s, j = apr(f1, numero_identificacao="0120"); t("3. aprovar com número que já existe: 409 e nada gravado", s == 409 and db("SELECT situacao FROM portal_fichas WHERE id=%s", (f1,))[0][0] == "pendente")
s, j = apr(f1, numero_identificacao="0125"); mC = j.get("membro_id")
t("3. aprovar com número manual: 200, cadastro nasce com o número digitado", s == 200 and mC and num(mC) == "0125")
t("3. a auditoria da aprovação registra o número aplicado", any((a[3] or {}).get("numero_identificacao", {}).get("depois") == "0125" for a in db("SELECT usuario_nome,perfil,antes,depois,resultado,created_at FROM auditoria WHERE operacao='portal_ficha_aprovada' ORDER BY id")))

# ---------- 4. numeração automática: considera também os números atribuídos manualmente; preserva zeros
s, j = call(adm, "/api/membros/identificacao/proximo"); t("4. sugestão considera os números manuais (maior numérico 0125 -> 0126) e ignora os alfanuméricos", s == 200 and j.get("proximo") == "0126")
t("4. a sugestão NÃO reserva nada (consultar duas vezes dá o mesmo número)", call(adm, "/api/membros/identificacao/proximo")[1].get("proximo") == "0126")
s, j, f2 = portal_novo("Davi Portal", "529982247")
s, j = apr(f2, numero_auto=True); mD = j.get("membro_id")
t("4. aprovação com 'Gerar próximo número automaticamente': recebe 0126", s == 200 and num(mD) == "0126")
t("4. o campo digitado é ignorado quando a geração automática está marcada", (lambda s2, j2: s2 == 201 and num(j2["id"]) == "0127")(*novo(nome="Auto Com Texto", numero_auto=True, numero_identificacao="5555")))
s, j = novo(nome="Auto Direto", numero_auto=True); t("4. cadastro administrativo com geração automática: 201 e número 0128", s == 201 and num(j["id"]) == "0128")
t("4. auditoria marca a origem (automatica)", any((a[3] or {}).get("origem") == "automatica" for a in aud("membro_identificacao_atribuida")))
t("4. cadastro SEM marcar a opção nunca recebe número sozinho", (lambda s2, j2: s2 == 400)(*novo(nome="Nao Auto")))
t("4. membro que já tem número não é renumerado pela opção automática (400, número intacto)", call(adm, f"/api/membros/{mD}", F(nome="Davi Portal", numero_auto=True), "PUT")[0] == 400 and num(mD) == "0126")
t("4. cálculo puro: 0120->0121, 0009->0010, 0000->0001, 9999->10000, 7->8, sem número->None",
  [A.calcular_proximo_numid(x) for x in ("0120", "0009", "0000", "9999", "7", None)] == ["0121", "0010", "0001", "10000", "0008", "0001"])
# cadastro excluído logicamente continua ocupando o número (nunca reaproveitado)
s, j = novo(nome="Vai Sair", numero_identificacao="0140"); mX = j["id"]
t("4. exclusão lógica do maior número NÃO libera o número (próximo continua 0141)", call(adm, f"/api/membros/{mX}", None, "DELETE")[0] == 200 and call(adm, "/api/membros/identificacao/proximo")[1].get("proximo") == "0141")

# ---------- 5. edição de número já atribuído (auditoria: antes, depois, responsável, data)
s, j = call(adm, f"/api/membros/{m0120}", F(nome="Ana Zero", numero_identificacao="0130"), "PUT")
t("5. administrador edita número já atribuído (0120 -> 0130)", s == 200 and num(m0120) == "0130")
al = aud("membro_identificacao_alterada")
t("5. auditoria guarda valor anterior, novo valor, responsável e data", len(al) == 1 and al[0][2] == {"numero_identificacao": "0120"} and al[0][3]["numero_identificacao"] == "0130" and al[0][0] == "Administrador" and al[0][5])
t("5. a alteração também aparece no diff de 'membro_alterado'", any((a[3] or {}).get("numero_identificacao", {}).get("antes") == "0120" for a in aud("membro_alterado")))
t("5. editar SEM enviar o campo do número não mexe no número (campo ausente = não mexer)", call(adm, f"/api/membros/{m0120}", {k: v for k, v in F(nome="Ana Zero").items()}, "PUT")[0] == 200 and num(m0120) == "0130")
n_aud = db("SELECT count(*) FROM auditoria")[0][0]
call(adm, f"/api/membros/{m0120}", F(nome="Ana Zero", numero_identificacao="0130", telefone="(21) 99999-0000"), "PUT")
t("5. salvar de novo com o MESMO número não gera registro de mudança de número", len(aud("membro_identificacao_alterada")) == 1 and db("SELECT count(*) FROM auditoria")[0][0] > n_aud)
s, j = call(adm, f"/api/membros/{m0120}", F(nome="Ana Zero", numero_identificacao=""), "PUT"); t("5. número já atribuído não pode ser apagado (400, número intacto)", s == 400 and num(m0120) == "0130")
t("5. a auditoria é imutável (sem UPDATE/DELETE)", bloqueado("UPDATE auditoria SET motivo='x'") and bloqueado("DELETE FROM auditoria"))
t("5. o id interno do membro não mudou com a edição do número", db("SELECT id FROM membros WHERE nome='Ana Zero'")[0][0] == m0120)

# ---------- 6. duplicidade
s, j = novo(nome="Dup Um", numero_identificacao="0130"); t("6. cadastro novo com número já usado: 409, nada criado", s == 409 and "já está atribuído" in msgs(j) and not db("SELECT 1 FROM membros WHERE nome='Dup Um'"))
s, j = novo(nome="Dup Dois", numero_identificacao="a-12/b"); t("6. duplicidade ignora maiúsculas/minúsculas ('a-12/b' x 'A-12/B')", s == 409)
s, j = call(adm, f"/api/membros/{mD}", F(nome="Davi Portal", numero_identificacao="0130"), "PUT"); t("6. editar para número de OUTRO cadastro: 409 e ninguém é sobrescrito", s == 409 and num(mD) == "0126" and num(m0120) == "0130")
t("6. outro congregação, mesma igreja: o número também não repete (numeração única na igreja)", novo(nome="Dup Tres", congregacao_id=ct, numero_identificacao="0130")[0] == 409)
t("6. índice único no banco: duplicata (inclusive cadastro excluído) é barrada", bloqueado("INSERT INTO membros(nome,nome_busca,numero_identificacao) VALUES('Direto','direto','0130')") and bloqueado("INSERT INTO membros(nome,nome_busca,numero_identificacao) VALUES('Direto','direto','0140')"))
try:
    with psycopg.connect(url) as c: c.execute("INSERT INTO membros(nome,nome_busca,numero_identificacao) VALUES('Direto','direto','0130')")
except psycopg.errors.UniqueViolation as e: t("6. o conflito do índice é reconhecido pela mensagem própria (e não confundido com CPF)", A.conflito_unico(e))
t("6. formato é garantido também no banco (CHECK)", bloqueado("INSERT INTO membros(nome,nome_busca,numero_identificacao) VALUES('Direto','direto','1 2')"))

# ---------- 7. dois secretários gerando números ao mesmo tempo
def rajada(n, corpo_fn):
    clientes = [entrar("admin", "senha-de-teste-123") for _ in range(n)]; out = [None] * n
    def w(i): out[i] = call(clientes[i], "/api/membros", corpo_fn(i))
    th = [threading.Thread(target=w, args=(i,)) for i in range(n)]
    [x.start() for x in th]; [x.join() for x in th]; return out
ini = int(call(adm, "/api/membros/identificacao/proximo")[1]["proximo"])
o = rajada(6, lambda i: F(nome=f"Simultaneo {i}", numero_auto=True))
nums = sorted(num(r[1]["id"]) for r in o if r[0] == 201)
t("7. seis gerações automáticas simultâneas: todas 201", all(r[0] == 201 for r in o))
t("7. nenhum número repetido e sequência contínua, sem buracos", len(set(nums)) == 6 and nums == [str(ini + k).zfill(4) for k in range(6)])
o = rajada(4, lambda i: F(nome=f"Disputa {i}", numero_identificacao="0900"))
t("7. quatro gravações manuais do MESMO número: exatamente uma vence, as outras recebem 409", sorted(r[0] for r in o) == [201, 409, 409, 409] and db("SELECT count(*) FROM membros WHERE numero_identificacao='0900'")[0][0] == 1)
t("7. a tentativa perdedora informa o secretário e não grava nada", all(("já está atribuído" in msgs(r[1]) or "nova" in msgs(r[1]).lower() or "tente novamente" in msgs(r[1]).lower()) for r in o if r[0] == 409) and db("SELECT count(*) FROM membros WHERE nome LIKE 'Disputa %'")[0][0] == 1)

# ---------- 8. zeros à esquerda e largura da sequência
s, j = novo(nome="Largura", numero_identificacao="0009"); mL = j["id"]
t("8. '0009' continua '0009' (nunca vira 9)", num(mL) == "0009")
t("8. '121' digitado grava '0121' (4 dígitos) e '0121' de novo é duplicado", novo(nome="Sem Zero", numero_identificacao="121")[0] == 201 and db("SELECT numero_identificacao FROM membros WHERE nome='Sem Zero'")[0][0] == "0121" and novo(nome="Sem Zero 2", numero_identificacao="0121")[0] == 409)

# ---------- 9. permissões: só o Administrador atribui/altera
call(adm, "/api/usuarios", dict(nome="Secretaria Matriz", login="secmz", senha="senha-sec-123", perfil="usuario", congregacoes=[mz]))
sec = entrar("secmz", "senha-sec-123")
s, r = novo(nome="Do Comum", numero_identificacao="0300"); mS = r["id"]
t("9. administrador cadastra membro da Matriz para os testes de permissão", s == 201)
t("9. usuário comum NÃO consulta a sugestão do próximo número (403)", call(sec, "/api/membros/identificacao/proximo")[0] == 403)
s, j = call(sec, f"/api/membros/{mS}", F(nome="Do Comum", numero_identificacao="0301"), "PUT")
t("9. usuário comum NÃO altera o número (403, número intacto)", s == 403 and num(mS) == "0300" and "Administrador" in msgs(j))
t("9. a tentativa negada fica na auditoria (resultado 'negado')", any(a[4] == "negado" for a in aud("membro_identificacao_negada")))
t("9. usuário comum NÃO usa a geração automática (403)", call(sec, f"/api/membros/{mS}", F(nome="Do Comum", numero_auto=True), "PUT")[0] == 403 and num(mS) == "0300")
t("9. usuário comum NÃO apaga o número (403)", call(sec, f"/api/membros/{mS}", F(nome="Do Comum", numero_identificacao=""), "PUT")[0] == 403 and num(mS) == "0300")
s, j = call(sec, f"/api/membros/{mS}", F(nome="Do Comum Editado", numero_identificacao="0300"), "PUT")
t("9. usuário comum continua editando os demais dados; o número é preservado", s == 200 and num(mS) == "0300" and db("SELECT nome FROM membros WHERE id=%s", (mS,))[0][0] == "Do Comum Editado")
s, j = call(sec, f"/api/membros/{mS}", F(nome="Do Comum Editado 2"), "PUT")
t("9. edição sem enviar o campo também preserva o número", s == 200 and num(mS) == "0300")
s, j = novo(sec, nome="Novo Do Comum", numero_identificacao="0302")
t("9. usuário comum não cria cadastro novo (precisa de número e só o Administrador atribui): 403", s == 403 and not db("SELECT 1 FROM membros WHERE nome='Novo Do Comum'") and not db("SELECT 1 FROM membros WHERE numero_identificacao='0302'"))
# o membro, pelo portal, não altera a própria identificação (atualização)
s, j, _ = portal_novo("Eva Portal", "123456789"); fE = db("SELECT max(id) FROM portal_fichas")[0][0]
mE = apr(fE, numero_identificacao="0400")[1]["membro_id"]
_ip[0] += 1; eb = {"REMOTE_ADDR": f"10.89.0.{_ip[0]}"}
cm = A.app.test_client(); cm.get("/membro", environ_base=eb)
cp = db("SELECT cpf FROM membros WHERE id=%s", (mE,))[0][0]
cm.post("/membro", data={"codigo": cod, "cpf": cp, "acao": "atualizar", "csrf": tok(cm)}, environ_base=eb)
dados = call(cm, "/api/portal/meu-cadastro")[1]
corpo = {k: v for k, v in dados.items() if k in A.PORTAL_EDITAVEIS}; corpo.update(logradouro="Rua Nova", numero_identificacao="0401", numero_auto=True)
s, j = call(cm, "/api/portal/meu-cadastro", corpo, "PUT")
fU = db("SELECT max(id) FROM portal_fichas WHERE tipo='atualizacao'")[0][0]
t("9. membro envia atualização pelo portal tentando mudar a identificação: ficha pendente sem esse campo", s == 200 and fU and "numero_identificacao" not in db("SELECT dados FROM portal_fichas WHERE id=%s", (fU,))[0][0] and num(mE) == "0400")
t("9. aprovar a atualização preserva o número oficial (0400)", call(adm, f"/api/portal/fichas/{fU}/aprovar", {**call(adm, f"/api/membros/{mE}")[1], **db("SELECT dados FROM portal_fichas WHERE id=%s", (fU,))[0][0]})[0] == 200 and num(mE) == "0400")
t("9. usuário de portal não alcança a rota de sugestão (nega)", call(cm, "/api/membros/identificacao/proximo")[0] in (401, 403))

# ---------- regularização gradual de cadastros antigos (sem número) e tela
ant = db("SELECT id FROM membros WHERE nome='Antigo Um'")[0][0]
full = F(nome="Antigo Um", cpf="", sem_cpf=True)
s, j = call(adm, f"/api/membros/{ant}", full, "PUT")
t("antigo sem número: editar os demais dados NÃO é bloqueado (regularização gradual)", s == 200 and num(ant) is None)
s, j = call(adm, f"/api/membros/{ant}", F(nome="Antigo Um", numero_identificacao="0050"), "PUT")
t("antigo sem número: o administrador regulariza depois, atribuindo o número", s == 200 and num(ant) == "0050" and any(a[2] == {"numero_identificacao": None} for a in aud("membro_identificacao_atribuida")))
t("antigo Dois continua sem número (nada foi atribuído em massa)", num(db("SELECT id FROM membros WHERE nome='Antigo Dois'")[0][0]) is None)
html = adm.get("/").get_data(as_text=True)
t("tela: seção 'Identificação da igreja' compacta (campo curto, opção automática, texto curto)", all(x in html for x in ("Identificação da igreja", "mf-idn", "Gerar próximo número", "Uso interno da secretaria")) and "Número oficial utilizado nas fichas físicas" not in html)
t("tela de membros: bloco 'Acesso ao Portal do Membro' removido", "mfacesso" not in html and "Acesso ao Portal do Membro" not in html and "acessoVer" not in html)
cf = html[html.index('<section id="cf"'):html.index('<section id="pf"')]
fp = html[html.index('<section id="fp"'):html.index('<section id="au"')]
t("Configuração não tem mais a aba Portal do Membro, mas mantém Faixa etária e Fonte", "tab-pm" not in cf and "Portal do Membro" not in cf and "tab-fx" in cf and "tab-fonte" in cf)
t("Fichas do Portal tem a seção Portal do Membro (mesmos controles: chave, senha, copiar, nova senha)", all(x in fp for x in ("tab-fp-pm", 'id="fp-pm"', 'id="pm-sw"', 'id="pm-cod"', 'id="pm-ns"', 'id="pm-cm"')) and html.count('id="pm-sw"') == 1)
ptl = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", "portal.html"), encoding="utf-8").read()
t("Portal do Membro: o formulário do membro NÃO tem o campo de número de identificação", "numero_identificacao" not in ptl and "numid" not in ptl.lower() and "numero_identificacao" not in A.PORTAL_EDITAVEIS)
htmlu = sec.get("/").get_data(as_text=True)
t("usuário comum não recebe a tela Fichas do Portal nem o painel do Portal do Membro (e a API nega)", 'id="fp"' not in htmlu and 'id="pm-sw"' not in htmlu and call(sec, "/api/config/portal-membro")[0] == 403 and call(sec, "/api/portal/fichas")[0] == 403)
t("administrador alcança o painel pela mesma API de antes (200)", call(adm, "/api/config/portal-membro")[0] == 200)
t("o id interno e o histórico dos membros não foram tocados", db("SELECT count(*) FROM historico_membro")[0][0] > 0 and bloqueado("DELETE FROM membros WHERE id=%s", (ant,)))

print(f"\nAprovados: {sum(res)} | Reprovados: {len(res)-sum(res)} (JS no navegador não é coberto por este script)"); sys.exit(0 if all(res) else 1)
