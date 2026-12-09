"""Fotos no Cloudflare R2 (API S3). O banco guarda no lugar da imagem uma REFERÊNCIA curta (sha256 + tamanho),
por isso não há migration e os gatilhos de versão/imutabilidade continuam valendo. Fotos antigas (bytes no banco)
são lidas como antes. Sem as variáveis R2_*, nada muda: a foto continua no banco. Nada é gravado em disco.
O objeto tem o nome do próprio sha256: nunca é sobrescrito nem apagado pelo sistema."""
import os, re, hashlib

_REF = re.compile(rb"\x00R2:1:([0-9a-f]{64}):([0-9]{1,8})")
_VARS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")
_cli = None

class ErroArmazenamento(Exception):
    pass

def _env(n): return os.environ.get(n, "").strip()

def ativo():
    tem = [n for n in _VARS if _env(n)]
    if tem and len(tem) < len(_VARS):
        raise ErroArmazenamento("Configuração do R2 incompleta. Faltam: " + ", ".join(n for n in _VARS if n not in tem))
    return bool(tem)

def cliente():
    global _cli
    if _cli is None:
        import boto3
        from botocore.config import Config
        _cli = boto3.client("s3", region_name="auto",
            endpoint_url=_env("R2_ENDPOINT") or f"https://{_env('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com",
            aws_access_key_id=_env("R2_ACCESS_KEY_ID"), aws_secret_access_key=_env("R2_SECRET_ACCESS_KEY"),
            config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=15, retries={"max_attempts": 3},
                          request_checksum_calculation="when_required", response_checksum_validation="when_required"))
    return _cli

def ref(v):
    return _REF.fullmatch(bytes(v)) if v is not None else None

def _chave(sha): return f"{_env('R2_PREFIX')}fotos/{sha}"

def guardar(dados, tipo):
    """Valor a gravar na coluna: referência (R2 ativo) ou os próprios bytes."""
    if not ativo(): return dados
    sha = hashlib.sha256(dados).hexdigest()
    try: cliente().put_object(Bucket=_env("R2_BUCKET"), Key=_chave(sha), Body=dados, ContentType=tipo)
    except Exception as e: raise ErroArmazenamento(f"falha ao enviar ao R2 ({type(e).__name__})") from e
    return f"\x00R2:1:{sha}:{len(dados)}".encode()

def carregar(v):
    """Bytes da imagem, venha ela do banco (antiga) ou do R2; confere a integridade."""
    m = ref(v)
    if not m: return bytes(v)
    if not ativo(): raise ErroArmazenamento("a foto está no R2, mas as variáveis R2_* não estão configuradas")
    sha = m.group(1).decode()
    try: dados = cliente().get_object(Bucket=_env("R2_BUCKET"), Key=_chave(sha))["Body"].read()
    except Exception as e: raise ErroArmazenamento(f"falha ao ler do R2 ({type(e).__name__})") from e
    if hashlib.sha256(dados).hexdigest() != sha: raise ErroArmazenamento("arquivo no R2 diferente do registrado")
    return dados

def tamanho(v):
    m = ref(v)
    return int(m.group(2)) if m else len(v)
