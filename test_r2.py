"""R2 de ponta a ponta: PostgreSQL de teste (_test, é zerado) + servidor S3 simulado (moto). Não usa o R2 real."""
import os, sys, base64, io
url = os.environ.get("TEST_DATABASE_URL", "")
if not url.split("?")[0].endswith("_test"): sys.exit("TEST_DATABASE_URL deve terminar em _test")
from moto.server import ThreadedMotoServer
srv = ThreadedMotoServer(port=5077, verbose=False); srv.start()
os.environ.update(DATABASE_URL=url, SECRET_KEY="chave-de-teste", ADMIN_PASSWORD="senha-de-teste-123", ADMIN_LOGIN="admin", DEV_SEM_LOGIN="1", HOST="127.0.0.1", COOKIE_SECURE="0")
for k in ("DATABASE_URL_DIRECT", "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET", "R2_PREFIX"): os.environ.pop(k, None)
import psycopg, app as A, armazenamento as arm
from PIL import Image
with psycopg.connect(url, autocommit=True) as c: c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
A.init_db()
res = []
def t(n, ok): res.append(bool(ok)); print("OK   " if ok else "FALHA", n)
def jpg(cor):
    b = io.BytesIO(); Image.new("RGB", (80, 100), cor).save(b, "JPEG"); return b.getvalue()
def q(sql, p=()):
    with A.conn() as c: return c.execute(sql, p).fetchall()
with A.conn() as c:
    m = c.execute("INSERT INTO membros(nome,nome_busca,status) VALUES('Pessoa Teste','pessoa teste','Ativo') RETURNING id").fetchone()["id"]
    velha = jpg((200, 0, 0))
    c.execute("INSERT INTO membro_foto(membro_id,imagem,tipo,tamanho) VALUES(%s,%s,'image/jpeg',%s)", (m, velha, len(velha)))
cli = A.app.test_client()
foto = lambda: cli.get(f"/api/membros/{m}/foto")
t("sem R2: foto antiga abre do banco", foto().data == velha)
os.environ.update(R2_ACCOUNT_ID="x", R2_ACCESS_KEY_ID="x", R2_SECRET_ACCESS_KEY="x", R2_BUCKET="teste", R2_ENDPOINT="http://127.0.0.1:5077")
arm.cliente().create_bucket(Bucket="teste", CreateBucketConfiguration={"LocationConstraint": "auto"})
t("com R2: foto antiga continua abrindo", foto().data == velha)
A.migrar_fotos_cli(False); t("simulação não altera nada", not arm.ref(q("SELECT imagem FROM membro_foto")[0]["imagem"]))
t("migração aplica", A.migrar_fotos_cli(True))
r = q("SELECT imagem,tamanho FROM membro_foto")[0]
t("banco guarda só a referência e o tamanho real", arm.ref(r["imagem"]) and r["tamanho"] == len(velha))
t("foto migrada abre idêntica", foto().data == velha)
t("original preservado nas versões", bytes(q("SELECT imagem FROM membro_foto_versoes")[0]["imagem"]) == velha)
t("repetir a migração não duplica", A.migrar_fotos_cli(True) and len(q("SELECT 1 FROM membro_foto_versoes")) == 1)
nova = arm.guardar(jpg((0, 200, 0)), "image/jpeg")
with A.conn() as c: c.execute("UPDATE membro_foto SET imagem=%s WHERE membro_id=%s", (nova, m))
t("troca de foto arquiva a referência anterior, que ainda abre", arm.carregar(q("SELECT imagem FROM membro_foto_versoes ORDER BY id DESC LIMIT 1")[0]["imagem"]) == velha)
with A.conn() as c: t("carteirinha usa a foto do R2", A._cart_foto(c, m))
t("verificar-r2 íntegro", A.verificar_r2_cli()); t("verificar-integridade continua OK", A.verificar_integridade_cli())
arm.cliente().delete_object(Bucket="teste", Key="fotos/" + arm.ref(nova).group(1).decode())
t("arquivo ausente: 503, sem derrubar o sistema", foto().status_code == 503)
t("verificar-r2 acusa o ausente", not A.verificar_r2_cli())
os.environ.pop("R2_BUCKET")
try: arm.ativo(); t("configuração incompleta é recusada", False)
except arm.ErroArmazenamento: t("configuração incompleta é recusada", True)
srv.stop(); print(f"\nAprovados: {sum(res)} | Reprovados: {len(res)-sum(res)}"); sys.exit(0 if all(res) else 1)
