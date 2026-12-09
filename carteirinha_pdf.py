"""Gerador do PDF de carteirinhas: UM arquivo em folhas A4, até 4 membros por folha (frente | verso lado a lado, para dobrar).

MODELO "CARTÃO DE MEMBRO" (Igreja Evangélica Assembleia de Deus em Expansão), reproduzido da arte oficial do cliente
(arquivo CorelDRAW "Cartão - 0120"): mesmas medidas (90 x 61,3 mm), mesmo fundo (ondas azuis, faixa e peixe), mesmos logotipos e
as posições, tamanhos e cores de texto medidos na arte. As coordenadas abaixo estão em CENTÍMETROS a partir do canto superior
esquerdo do cartão, exatamente como na arte original.

ARQUIVOS DA ARTE (já incluídos no projeto):
  static/images/carteirinha_fundo_frente.jpg  fundo da frente (ondas, faixa azul e peixe), 600 dpi
  static/images/carteirinha_fundo_verso.jpg   fundo do verso, 600 dpi
  static/images/carteirinha_logo_frente.png   logotipo com o globo (frente), fundo transparente
  static/images/carteirinha_logo_verso.png    logotipo "ADE" (verso), fundo transparente
  static/fonts/carteirinha/*.ttf              fontes livres equivalentes às da arte (licenças em licencas/)
Se algum arquivo faltar, o cartão continua sendo gerado (fundo liso e fontes padrão do PDF), nunca quebra a emissão.

Fontes da arte -> fontes livres usadas: Calisto MT -> Crimson Text; Humanst521 BT -> Gillius ADF; Times New Roman -> Liberation Serif;
Arial -> Liberation Sans; Arial Black -> Archivo Black; Open Sans, Roboto, Roboto Condensed e Montserrat são as mesmas da arte.

Os textos fixos (nome da igreja, endereço, pastor, avisos, versículo, prefixo do número) ficam em MODELO, logo abaixo.
O QR Code NÃO é desenhado: não faz parte do modelo aprovado.
Dependência: reportlab (traz o Pillow). Importada só ao gerar, para o resto do sistema funcionar mesmo sem ela."""
import io, os
from datetime import date, datetime

MODELO = dict(
    largura_mm=90.0, altura_mm=61.3,     # medidas da arte original (cada lado do cartão)
    prefixo_numero="ADE",                # aparece como "ADE - 0120" (o número gravado no cadastro continua só "0120")
    igreja_linhas=("IGREJA EVANGÉLICA", "ASSEMBLEIA DE DEUS", "EM EXPANSÃO"),
    titulo="CARTÃO DE MEMBRO",
    igreja_verso="IGREJA EVANGÉLICA ASSEMBLEIA DE DEUS EM EXPANSÃO",
    endereco=("AV. SENADOR DOUTEL DE ANDRADE, 522", "EXPANSÃO B - PAPUCAIA"),
    avisos_verso=("-Este cartão é pessoal e intransferível;",          # uma linha da arte por item (mesmas quebras do original)
                  "-Válido somente com Carta de Recomendação;",
                  "-Devolvê-lo à Secretaria em caso de desligamento",
                  "ou mudança para outros campos eclesiásticos."),
    versiculo=("‘Mas vós sois a geração eleita, o sacerdócio real, o povo adquirido, para que",
               "anuncieis as virtudes daquele que vos chamou das trevas para sua maravilhosa luz.’ 1Pe 2:9"),
    pastor=("Pr. Antônio Parrini", "Pr. Presidente"),
    emissao=None,                        # None = data de hoje (America/Sao_Paulo) no momento de gerar o arquivo
)

_AQUI = os.path.dirname(os.path.abspath(__file__))
_IMG = os.path.join(_AQUI, "static", "images")
_FONTES_DIR = os.path.join(_AQUI, "static", "fonts", "carteirinha")
_REF_W, _REF_H = 9.0, 6.13          # medidas da arte em cm; tudo é escalado para largura_mm x altura_mm

# cores da arte
NAVY = (0x19 / 255, 0x2e / 255, 0x54 / 255)    # #192e54 número, nome da igreja, título, moldura da foto
PRETO = (0x1b / 255, 0x19 / 255, 0x18 / 255)   # #1b1918 rótulos, dados e bordas das caixas da frente
BORDA_VERSO = (0x07 / 255, 0x1d / 255, 0x47 / 255)  # #071d47 bordas das caixas do verso
AZUL_EMISSAO = (0x6a / 255, 0xa7 / 255, 0xfc / 255)  # #6aa7fc data de emissão
BRANCO = (1, 1, 1)
AZUL_FAIXA = (1 / 255, 74 / 255, 175 / 255)    # faixa (só usada se o fundo oficial não estiver presente)

# papel -> (arquivo .ttf, fonte padrão do PDF se o arquivo faltar)
_FONTES = {
    "numero":    ("ArchivoBlack-Regular.ttf", "Helvetica-Bold"),
    "igreja":    ("Roboto-Black.ttf", "Helvetica-Bold"),
    "titulo":    ("OpenSans-ExtraBold.ttf", "Helvetica-Bold"),
    "rotulo":    ("CrimsonText-Regular.ttf", "Times-Roman"),
    "dado":      ("GilliusADF-Regular.ttf", "Helvetica"),
    "cargo":     ("LiberationSerif-Regular.ttf", "Times-Roman"),
    "arial":     ("LiberationSans-Regular.ttf", "Helvetica"),
    "cabecalho": ("Roboto-Regular.ttf", "Helvetica"),
    "condensada": ("RobotoCondensed-Regular.ttf", "Helvetica"),
    "pastor":    ("Montserrat-SemiBold.ttf", "Helvetica-Bold"),
    "foto":      ("OpenSans-Regular.ttf", "Helvetica"),
}
_REGISTRADAS = {}

def _fonte(papel):
    """Nome da fonte registrada no reportlab para o papel; cai para a fonte padrão do PDF se o .ttf não existir."""
    if papel in _REGISTRADAS: return _REGISTRADAS[papel]
    arq, padrao = _FONTES[papel]; nome = padrao
    caminho = os.path.join(_FONTES_DIR, arq)
    if os.path.isfile(caminho):
        try:
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.ttfonts import TTFont
            nome = "Cart-" + arq[:-4]
            if nome not in pdfmetrics.getRegisteredFontNames(): pdfmetrics.registerFont(TTFont(nome, caminho))
        except Exception:
            nome = padrao
    _REGISTRADAS[papel] = nome
    return nome

def foto_para_cartao(raw):
    """Bytes da foto do cadastro -> JPEG 4:5 (400x500), a proporção da moldura da arte; None se a imagem estiver ilegível."""
    try:
        from PIL import Image, ImageOps
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
        w, h = im.size; alvo = 4 / 5
        if w / h > alvo:
            nw = int(h * alvo); x = (w - nw) // 2; im = im.crop((x, 0, x + nw, h))
        else:
            nh = int(w / alvo); y = (h - nh) // 2; im = im.crop((0, y, w, y + nh))
        out = io.BytesIO(); im.resize((400, 500), Image.LANCZOS).save(out, "JPEG", quality=85); return out.getvalue()
    except Exception:
        return None

def _data(v):
    """date/datetime/'AAAA-MM-DD' -> 'DD/MM/AAAA'; vazio -> '–'."""
    if not v: return "–"
    if isinstance(v, (date, datetime)): return v.strftime("%d/%m/%Y")
    s = str(v)[:10]
    try: return datetime.strptime(s, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError: return s

def _hoje():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    except Exception:
        return date.today()

class _Ctx:
    """Converte cm da arte (origem no canto superior esquerdo) em pontos do PDF (origem no canto inferior esquerdo)."""
    def __init__(s, cv, W, H, registro):
        s.cv, s.W, s.H, s.reg = cv, W, H, registro
        s.sx, s.sy = W / _REF_W, H / _REF_H
    def X(s, cm): return cm * s.sx
    def Y(s, cm): return s.H - cm * s.sy
    def w(s, cm): return cm * s.sx
    def h(s, cm): return cm * s.sy

def _texto(c, x, base, txt, papel, tam, cor=PRETO, alinhar="e", esc=1.0, larg_max=None, tam_min=4.0):
    """Escreve uma linha. x/base em cm (base = linha de base). esc = largura horizontal da letra (como na arte, em que alguns
    textos são esticados ou condensados). Se não couber em larg_max: condensa até 75% da largura, depois reduz o tamanho
    e, no limite, abrevia com reticências (nunca estoura a caixa nem corta em silêncio)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    fonte = _fonte(papel); v = str(txt); t = float(tam)
    larg = (lambda s_, t_, e_: stringWidth(s_, fonte, t_) * e_)
    if larg_max is not None:
        lim = c.w(larg_max)
        while larg(v, t, esc) > lim and esc > 0.75: esc = max(0.75, esc - 0.01)
        while larg(v, t, esc) > lim and t > tam_min: t -= 0.25
        while larg(v, t, esc) > lim and len(v) > 1: v = v[:-2].rstrip() + "…"
    largura = larg(v, t, esc)
    px = c.X(x) - (largura / 2 if alinhar == "c" else largura if alinhar == "d" else 0)
    to = c.cv.beginText(); to.setFont(fonte, t); to.setHorizScale(esc * 100); to.setFillColorRGB(*cor)
    to.setTextOrigin(px, c.Y(base)); to.textOut(v); c.cv.drawText(to)
    if c.reg is not None: c.reg.append(v)

def _caixa(c, x, y, larg, alt, raio, cor=PRETO, esp=0.02):
    """Caixa branca de cantos arredondados (medidas em cm, como na arte)."""
    cv = c.cv; cv.saveState(); cv.setFillColorRGB(1, 1, 1); cv.setStrokeColorRGB(*cor); cv.setLineWidth(c.w(esp))
    cv.roundRect(c.X(x), c.Y(y + alt), c.w(larg), c.h(alt), c.w(raio), stroke=1, fill=1); cv.restoreState()

def _imagem(c, arq, x, y, larg, alt):
    caminho = os.path.join(_IMG, arq)
    if not os.path.isfile(caminho): return False
    try:
        c.cv.drawImage(caminho, c.X(x), c.Y(y + alt), c.w(larg), c.h(alt), mask="auto"); return True
    except Exception:
        return False

def _fundo(c, lado):
    if _imagem(c, f"carteirinha_fundo_{lado}.jpg", 0, 0, _REF_W, _REF_H): return
    # reserva, só se a arte não estiver no servidor: fundo azul-claro e a faixa da arte
    cv = c.cv; cv.setFillColorRGB(0.92, 0.95, 1.0); cv.rect(0, 0, c.W, c.H, stroke=0, fill=1)
    cv.setFillColorRGB(*AZUL_FAIXA)
    y0, y1 = (5.13, _REF_H) if lado == "frente" else (0.23, 1.051)
    cv.rect(0, c.Y(y1), c.W, c.h(y1 - y0), stroke=0, fill=1)

def _frente(c, m, foto, cfg):
    from reportlab.lib.utils import ImageReader
    cv = c.cv; _fundo(c, "frente")
    # número (prefixo + identificação), canto superior esquerdo
    num = f"{cfg['prefixo_numero']} - {m['numero_identificacao']}" if cfg["prefixo_numero"] else str(m["numero_identificacao"])
    _texto(c, 0.712, 0.82, num, "numero", 9.5, NAVY, larg_max=2.4)
    # logotipo e nome da igreja
    _imagem(c, "carteirinha_logo_frente.png", 3.185, 0.342, 1.512, 1.257)
    for ln, base, tam in zip(cfg["igreja_linhas"], (0.758, 1.004, 1.41), (8, 8, 11)):
        _texto(c, 4.884, base, ln, "igreja", tam, NAVY, larg_max=3.95)
    _texto(c, 5.997, 1.93, cfg["titulo"], "titulo", 10.5, NAVY, "c", larg_max=5.4)
    # foto 4:5 com moldura arredondada azul-marinho
    fx, fy, fw, fh, r = 0.543, 1.283, 2.342, 2.93, 0.108
    if foto:
        cv.saveState(); p = cv.beginPath(); p.roundRect(c.X(fx), c.Y(fy + fh), c.w(fw), c.h(fh), c.w(r)); cv.clipPath(p, stroke=0, fill=0)
        cv.drawImage(ImageReader(io.BytesIO(foto)), c.X(fx), c.Y(fy + fh), c.w(fw), c.h(fh)); cv.restoreState()
    else:
        cv.saveState(); cv.setFillColorRGB(1, 1, 1); cv.roundRect(c.X(fx), c.Y(fy + fh), c.w(fw), c.h(fh), c.w(r), stroke=0, fill=1); cv.restoreState()
        _texto(c, fx + fw / 2, fy + fh / 2 + 0.14, "FOTO", "foto", 11.5, (0, 0, 0), "c")
    cv.saveState(); cv.setStrokeColorRGB(*NAVY); cv.setLineWidth(c.w(0.047))
    cv.roundRect(c.X(fx), c.Y(fy + fh), c.w(fw), c.h(fh), c.w(r), stroke=1, fill=0); cv.restoreState()
    # cargo
    _texto(c, 0.618, 4.41, "Cargo Eclesiástico:", "rotulo", 5, PRETO, esc=1.15)
    _caixa(c, 0.508, 4.535, 2.419, 0.374, 0.054)
    _texto(c, 1.718, 4.75, m.get("cargo") or "Membro", "cargo", 7.5, PRETO, "c", esc=1.15, larg_max=2.25)
    # nome
    _texto(c, 3.707, 2.26, "Nome:", "rotulo", 5.5, PRETO, esc=1.15)
    _caixa(c, 3.485, 2.374, 5.001, 0.463, 0.067)
    _texto(c, 3.784, 2.665, m["nome"], "dado", 7.5, PRETO, esc=1.12, larg_max=4.58)
    # filiação (pai e mãe, uma linha cada, como na arte)
    _texto(c, 3.649, 3.075, "Filiação:", "rotulo", 5, PRETO, esc=1.15)
    _caixa(c, 3.513, 3.157, 4.951, 0.662, 0.096)
    pais = [str(x).strip() for x in (m.get("nome_pai"), m.get("nome_mae")) if x and str(x).strip()] or ["–"]
    for ln, base in zip(pais[:2], (3.375, 3.64) if len(pais) > 1 else (3.55,)):
        _texto(c, 3.697, base, ln, "dado", 7, PRETO, esc=1.12, larg_max=4.64)
    # datas
    for rot, val, by, bx, bw, base in (("Data de Nascimento:", _data(m.get("data_nascimento")), 4.001, 5.71, 2.746, 4.255),
                                       ("Data de Batismo:", _data(m.get("data_batismo")), 4.472, 5.70, 2.755, 4.725)):
        _texto(c, 3.53, base, rot, "rotulo", 6, PRETO, esc=1.15, larg_max=2.1)
        _caixa(c, bx, by, bw, 0.374, 0.054)
        _texto(c, bx + bw / 2, base, val, "dado", 7.5, PRETO, "c", esc=1.2, larg_max=bw - 0.2)
    # faixa inferior (já está no fundo): emissão e endereço
    emi = cfg["emissao"] or _hoje()
    emi = emi.strftime("%d-%m-%Y") if isinstance(emi, (date, datetime)) else str(emi)
    _texto(c, 0.925, 5.62, emi, "arial", 5, AZUL_EMISSAO, "c", esc=1.12, larg_max=1.6)
    _texto(c, 0.925, 5.875, "EMISSÃO", "arial", 6, AZUL_EMISSAO, "c", esc=1.12, larg_max=1.6)
    for ln, base in zip(cfg["endereco"], (5.51, 5.70)):
        _texto(c, 4.861, base, ln, "arial", 5, BRANCO, "c", esc=1.55, larg_max=6.3)

def _verso(c, cfg):
    _fundo(c, "verso")
    _texto(c, 4.53, 0.77, cfg["igreja_verso"], "cabecalho", 9, BRANCO, "c", larg_max=8.6)
    # avisos
    _caixa(c, 0.696, 1.759, 5.862, 2.155, 0.233, BORDA_VERSO)
    for ln, base in zip(cfg["avisos_verso"][:4], (2.21, 2.63, 3.04, 3.45)):
        _texto(c, 0.879, base, ln, "condensada", 9, PRETO, esc=0.85, larg_max=5.55)
    _imagem(c, "carteirinha_logo_verso.png", 6.626, 1.813, 2.204, 2.05)
    # versículo
    _caixa(c, 0.707, 4.374, 7.634, 0.742, 0.178, BORDA_VERSO)
    vers = cfg["versiculo"]; vers = (vers,) if isinstance(vers, str) else tuple(vers)
    for ln, base in zip(vers[:2], (4.605, 4.87) if len(vers) > 1 else (4.79,)):
        _texto(c, 4.524, base, ln, "condensada", 6, PRETO, "c", esc=0.96, larg_max=7.4)
    # assinatura
    for ln, base in zip(cfg["pastor"], (5.49, 5.79)):
        _texto(c, 4.5, base, ln, "pastor", 7, (0, 0, 0), "c", esc=1.05, larg_max=6.0)

# folha de impressão: A4 em pé; cada membro é uma tira FRENTE | VERSO (180 x 61,3 mm) que se dobra ao meio
POR_FOLHA = 4                                   # máximo que cabe na A4 sem reduzir o cartão
TOPO_MM, ESPACO_MM = 16.0, 5.0                  # margem superior e espaço entre as tiras (para o corte)

def _marcas(cv, x, y, W, H, mm):
    """Contorno fino para o corte e marcas da dobra (fora do cartão, não aparecem na carteirinha pronta)."""
    cv.saveState(); cv.setLineWidth(0.25); cv.setStrokeColorRGB(0.6, 0.6, 0.6)
    cv.rect(x, y, 2 * W, H, stroke=1, fill=0)
    for px in (x, x + 2 * W):                   # corte vertical
        cv.line(px, y + H + 0.5 * mm, px, y + H + 2 * mm); cv.line(px, y - 0.5 * mm, px, y - 2 * mm)
    for py in (y, y + H):                       # corte horizontal
        cv.line(x - 6 * mm, py, x - 1 * mm, py); cv.line(x + 2 * W + 1 * mm, py, x + 2 * W + 6 * mm, py)
    cv.setDash(2, 2)                            # dobra, no meio
    cv.line(x + W, y + H + 0.5 * mm, x + W, y + H + 2 * mm); cv.line(x + W, y - 0.5 * mm, x + W, y - 2 * mm)
    cv.restoreState()

def montar_pdf(itens, obter_foto=lambda mid: None, titulo="Carteirinhas", cfg=None, comprimir=True, registro=None):
    """itens: lista de dicts (id, nome, numero_identificacao, cargo, nome_pai, nome_mae, data_nascimento, data_batismo).
    Retorna (bytes_do_pdf, total_de_folhas). Folha A4 com até 4 membros; frente à esquerda e verso à direita, encostados,
    no tamanho real: imprimir em um lado só, cortar, dobrar ao meio e plastificar.
    registro: lista opcional que recebe, em ordem, cada texto escrito (usada pelos testes, pois as fontes ficam embutidas no PDF).
    comprimir=False só para testes."""
    from reportlab.pdfgen import canvas
    from reportlab.lib.units import mm
    from reportlab.lib.pagesizes import A4
    cfg = {**MODELO, **(cfg or {})}
    W, H = cfg["largura_mm"] * mm, cfg["altura_mm"] * mm
    buf = io.BytesIO(); cv = canvas.Canvas(buf, pagesize=A4, pageCompression=1 if comprimir else 0)
    cv.setTitle(titulo); cv.setAuthor("Secretaria Geral"); cv.setCreator("Secretaria Geral")
    cv.setViewerPreference("PrintScaling", "None")     # pede ao leitor para imprimir em tamanho real
    c = _Ctx(cv, W, H, registro)
    x = (A4[0] - 2 * W) / 2
    folhas = 0
    for i, m in enumerate(itens):
        pos = i % POR_FOLHA
        y = A4[1] - TOPO_MM * mm - H - pos * (H + ESPACO_MM * mm)
        for dx, desenhar in ((0, lambda: _frente(c, m, obter_foto(m["id"]), cfg)), (W, lambda: _verso(c, cfg))):
            cv.saveState(); cv.translate(x + dx, y)
            p = cv.beginPath(); p.rect(0, 0, W, H); cv.clipPath(p, stroke=0, fill=0)
            desenhar(); cv.restoreState()
        _marcas(cv, x, y, W, H, mm)
        if pos == POR_FOLHA - 1 or i == len(itens) - 1:
            cv.showPage(); folhas += 1
    cv.save()
    return buf.getvalue(), folhas
