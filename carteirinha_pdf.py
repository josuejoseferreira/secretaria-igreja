"""Gerador do PDF de carteirinhas: UM arquivo, com FRENTE e VERSO de cada membro em páginas consecutivas.

MODELO "CARTÃO DE MEMBRO" (Igreja Evangélica Assembleia de Deus em Expansão): frente com número, foto, cargo, nome, filiação,
nascimento, batismo, emissão e endereço; verso com avisos, versículo e assinatura do pastor presidente.
O QR Code NÃO é desenhado: só entra se fizer parte do modelo aprovado.

ARTE: o fundo (peixe azul e ondas) é desenhado em vetor, sem arquivo externo. Para usar a arte oficial, coloque os arquivos abaixo em
`static/images/` (se existirem, substituem o desenho; se não existirem, o sistema usa o desenho vetorial):
  - carteirinha_logo.png          logotipo (de preferência PNG com fundo transparente, 600 px ou mais)
  - carteirinha_fundo_frente.png  fundo da frente (proporção 85,6 x 54 mm; 1011 x 638 px ou maior)
  - carteirinha_fundo_verso.png   fundo do verso (mesma proporção)
Os textos fixos (nome da igreja, endereço, pastor, avisos do verso, prefixo do número) ficam em MODELO, logo abaixo.

Dependência: reportlab (traz o Pillow). Importada só ao gerar, para o resto do sistema funcionar mesmo sem ela."""
import io, os
from datetime import date, datetime

MODELO = dict(
    largura_mm=85.6, altura_mm=54.0,     # formato de cartão (ISO/IEC 7810 ID-1); cada página = um lado do cartão
    prefixo_numero="ADE",                # aparece como "ADE - 0120" (o número gravado no cadastro continua só "0120")
    igreja_linhas=("IGREJA EVANGÉLICA", "ASSEMBLEIA DE DEUS", "EM EXPANSÃO"),
    titulo="CARTÃO DE MEMBRO",
    igreja_verso="IGREJA EVANGÉLICA ASSEMBLEIA DE DEUS EM EXPANSÃO",
    endereco=("AV. SENADOR DOUTEL DE ANDRADE, 522", "EXPANSÃO B - PAPUCAIA"),
    avisos_verso=("-Este cartão é pessoal e intransferível;",
                  "-Válido somente com Carta de Recomendação;",
                  "-Devolvê-lo à Secretaria em caso de desligamento ou mudança para outros campos eclesiásticos."),
    versiculo="‘Mas vós sois a geração eleita, o sacerdócio real, o povo adquirido, para que anuncieis as virtudes daquele que vos chamou das trevas para sua maravilhosa luz.’ 1 Pe 2:9",
    pastor=("Pr. Antônio Parrini", "Pr. Presidente"),
    emissao=None,                        # None = data de hoje (America/Sao_Paulo) no momento de gerar o arquivo
)

AZUL = (0.07, 0.17, 0.45)       # azul-marinho dos textos
AZUL_ESC = (0.03, 0.12, 0.40)   # faixas
AZUL_PEIXE = (0.10, 0.36, 0.72)
_IMG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "images")
FS = 0.78   # fator das fontes: os tamanhos abaixo são do desenho de referência e são reduzidos para o cartão real
_REF_W, _REF_H = 502.0, 355.0   # medidas do desenho de referência (cada cartão do modelo); tudo é escalado para o tamanho real

def foto_para_cartao(raw):
    """Bytes da foto do cadastro -> JPEG 3:4 reduzido (300x400) para caber bem no cartão; None se a imagem estiver ilegível."""
    try:
        from PIL import Image, ImageOps
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
        w, h = im.size; alvo = 3 / 4
        if w / h > alvo:
            nw = int(h * alvo); x = (w - nw) // 2; im = im.crop((x, 0, x + nw, h))
        else:
            nh = int(w / alvo); y = (h - nh) // 2; im = im.crop((0, y, w, y + nh))
        out = io.BytesIO(); im.resize((300, 400)).save(out, "JPEG", quality=85); return out.getvalue()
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
    """Converte as coordenadas do desenho de referência (px, origem no topo à esquerda) em pontos do PDF."""
    def __init__(s, cv, mm, W, H, cfg):
        s.cv, s.mm, s.W, s.H, s.cfg = cv, mm, W, H, cfg
        s.sx, s.sy = W / _REF_W, H / _REF_H
    def X(s, px): return px * s.sx
    def Y(s, py): return s.H - py * s.sy
    def w(s, px): return px * s.sx
    def h(s, py): return py * s.sy

def _caber(c, txt, fonte, tam, larg_px, minimo=4.5):
    """Reduz a fonte até caber em larg_px; no limite, corta com reticências (nunca estoura nem corta em silêncio)."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    larg = c.w(larg_px); t = tam; v = str(txt)
    while stringWidth(v, fonte, t) > larg and t > minimo: t -= 0.25
    while stringWidth(v, fonte, t) > larg and len(v) > 1: v = v[:-2].rstrip() + "…"
    return v, t

def _texto(c, px, py, txt, fonte, tam, larg_px, cor=AZUL, centro=False):
    v, t = _caber(c, txt, fonte, tam * FS, larg_px)
    c.cv.setFillColorRGB(*cor); c.cv.setFont(fonte, t)
    (c.cv.drawCentredString if centro else c.cv.drawString)(c.X(px), c.Y(py), v)

def _caixa(c, px, py, larg, alt, raio=8, esp=0.8, cor=(0.35, 0.40, 0.55)):
    cv = c.cv; cv.setFillColorRGB(1, 1, 1); cv.setStrokeColorRGB(*cor); cv.setLineWidth(esp)
    cv.roundRect(c.X(px), c.Y(py + alt), c.w(larg), c.h(alt), min(c.w(raio), c.h(raio)), stroke=1, fill=1)

def _degrade(c, x, y, w, h, cores, vertical=False):
    cv = c.cv; cv.saveState(); p = cv.beginPath(); p.rect(x, y, w, h); cv.clipPath(p, stroke=0, fill=0)
    pts = [i / (len(cores) - 1) for i in range(len(cores))]
    if vertical: cv.linearGradient(x, y + h, x, y, cores, pts, extend=True)
    else: cv.linearGradient(x, y, x + w, y, cores, pts, extend=True)
    cv.restoreState()

def _peixe(c, cx, topo=-10, base=365, larg=170, inclina=0):
    """Peixe (ichthys) em vetor: duas curvas azuis grossas que se cruzam formando a cauda. cx/topo/base/larg no desenho de referência."""
    cv = c.cv; cv.saveState(); cv.setLineCap(1); cv.setStrokeColorRGB(*AZUL_PEIXE)
    meio = (topo + base) / 2; L = larg / 2
    def curva(sinal, espessura, cor):
        cv.setLineWidth(espessura * c.sx); cv.setStrokeColorRGB(*cor)
        p = cv.beginPath()
        p.moveTo(c.X(cx - sinal * L * 0.2), c.Y(topo))
        p.curveTo(c.X(cx + sinal * L * 1.25), c.Y(topo + (meio - topo) * 0.45), c.X(cx + sinal * L * 1.1), c.Y(meio + (base - meio) * 0.35), c.X(cx - sinal * L * 0.55), c.Y(base - 25))
        cv.drawPath(p, stroke=1, fill=0)
    curva(1, 15, AZUL_PEIXE); curva(-1, 15, (0.16, 0.45, 0.80))
    curva(1, 5, (0.55, 0.75, 0.97)); curva(-1, 5, (0.62, 0.80, 0.98))
    cv.restoreState()

def _ondas(c, forte=False):
    """Fundo claro com ondas brancas translúcidas (azul clarinho, como no modelo)."""
    cv, W, H = c.cv, c.W, c.H
    _degrade(c, 0, 0, W, H, [(0.62, 0.78, 0.97), (0.90, 0.95, 1.0), (0.70, 0.83, 0.98), (0.93, 0.96, 1.0)])
    cv.saveState(); cv.setFillAlpha(0.55); cv.setFillColorRGB(1, 1, 1)
    for k, (a, b, d, e) in enumerate([(0.10, 0.55, 0.45, 0.30), (0.40, 0.95, 0.85, 0.70), (0.0, 0.20, 0.50, 0.10)]):
        p = cv.beginPath(); p.moveTo(0, H * (a + 0.1 * k))
        p.curveTo(W * 0.3, H * (b), W * 0.55, H * (d - 0.35), W, H * (e + 0.1 * k)); p.lineTo(W, H * (e + 0.1 * k) - c.h(40));
        p.curveTo(W * 0.55, H * (d - 0.35) - c.h(30), W * 0.3, H * (b) - c.h(60), 0, H * (a + 0.1 * k) - c.h(50)); p.close()
        cv.drawPath(p, stroke=0, fill=1)
    cv.restoreState()

def _fundo(c, lado, peixe_cx):
    arq = os.path.join(_IMG, f"carteirinha_fundo_{lado}.png")
    if os.path.isfile(arq):
        c.cv.drawImage(arq, 0, 0, c.W, c.H); return
    _ondas(c); _peixe(c, peixe_cx)

def _logo(c, cx, cy, r, legenda=False):
    """Logotipo: usa static/images/carteirinha_logo.png se existir; senão desenha um selo simples com a sigla."""
    cv = c.cv; arq = os.path.join(_IMG, "carteirinha_logo.png")
    if os.path.isfile(arq):
        try:
            from reportlab.lib.utils import ImageReader
            ir = ImageReader(arq); iw, ih = ir.getSize(); esc = min(c.w(2 * r) / iw, c.h(2 * r) / ih)
            cv.drawImage(ir, c.X(cx) - iw * esc / 2, c.Y(cy) - ih * esc / 2, iw * esc, ih * esc, mask="auto"); return
        except Exception:
            pass
    R = c.w(r)
    cv.saveState(); cv.setFillColorRGB(1, 1, 1); cv.setStrokeColorRGB(*AZUL_PEIXE); cv.setLineWidth(1.4)
    cv.circle(c.X(cx), c.Y(cy), R, stroke=1, fill=1)
    cv.setFillColorRGB(0.95, 0.75, 0.15); cv.setFont("Helvetica-Bold", R * 0.40); cv.drawCentredString(c.X(cx), c.Y(cy) + R * 0.40, "+")
    cv.setFillColorRGB(*AZUL_ESC); cv.setFont("Helvetica-BoldOblique", R * 0.62); cv.drawCentredString(c.X(cx), c.Y(cy) - R * 0.30, "ADE")
    cv.restoreState()

def _frente(cv, mm, W, H, m, foto, cfg):
    from reportlab.lib.utils import ImageReader
    c = _Ctx(cv, mm, W, H, cfg); _fundo(c, "frente", 430)
    # número (prefixo + identificação), canto superior esquerdo
    num = f"{cfg['prefixo_numero']} - {m['numero_identificacao']}" if cfg["prefixo_numero"] else str(m["numero_identificacao"])
    _texto(c, 42, 43, num, "Helvetica-Bold", 11.5, 125, AZUL_ESC)
    # logotipo e nome da igreja
    _logo(c, 226, 50, 42)
    for (ln, py, tam) in zip(cfg["igreja_linhas"], (36, 56, 77), (8.6, 8.6, 10.4)):
        _texto(c, 277, py, ln, "Helvetica-Bold", tam, 200, AZUL_ESC)
    _texto(c, 345, 108, cfg["titulo"], "Helvetica-Bold", 11, 215, AZUL_ESC, centro=True)
    # foto 3:4 com moldura branca
    fx, fy, fw, fh = 32, 64, 130, 176
    if foto:
        cv.drawImage(ImageReader(io.BytesIO(foto)), c.X(fx), c.Y(fy + fh), c.w(fw), c.h(fh))
    else:
        cv.setFillColorRGB(0.93, 0.95, 0.99); cv.rect(c.X(fx), c.Y(fy + fh), c.w(fw), c.h(fh), stroke=0, fill=1)
        cv.setFillColorRGB(0.5, 0.56, 0.7); cv.setFont("Helvetica-Bold", 7); cv.drawCentredString(c.X(fx + fw / 2), c.Y(fy + fh / 2), "FOTO")
    cv.setStrokeColorRGB(1, 1, 1); cv.setLineWidth(1.6); cv.rect(c.X(fx), c.Y(fy + fh), c.w(fw), c.h(fh), stroke=1, fill=0)
    cv.setStrokeColorRGB(0.35, 0.40, 0.55); cv.setLineWidth(0.5); cv.rect(c.X(fx) - 1.1, c.Y(fy + fh) - 1.1, c.w(fw) + 2.2, c.h(fh) + 2.2, stroke=1, fill=0)
    # cargo
    _texto(c, 36, 253, "Cargo Eclesiástico:", "Times-Roman", 6.6, 130)
    _caixa(c, 30, 258, 135, 24, 9)
    _texto(c, 97, 275, m.get("cargo") or "Membro", "Helvetica-Bold", 8.6, 120, (0.1, 0.1, 0.1), centro=True)
    # nome e filiação
    _texto(c, 207, 125, "Nome:", "Times-Roman", 7, 60)
    _caixa(c, 197, 130, 278, 27, 9)
    _texto(c, 214, 149, m["nome"], "Times-BoldItalic", 8.8, 250, (0.1, 0.1, 0.1))
    _texto(c, 207, 171, "Filiação:", "Times-Roman", 7, 60)
    _caixa(c, 197, 176, 278, 40, 9)
    pais = [x for x in (m.get("nome_pai"), m.get("nome_mae")) if x and str(x).strip()] or ["–"]
    for ln, py in zip(pais[:2], (192, 209) if len(pais) > 1 else (200,)):
        _texto(c, 207, py, str(ln).strip(), "Times-BoldItalic", 8, 262, (0.1, 0.1, 0.1))
    # datas
    for rot, val, py in (("Data de Nascimento:", _data(m.get("data_nascimento")), 227), ("Data de Batismo:", _data(m.get("data_batismo")), 254)):
        _texto(c, 198, py + 17, rot, "Times-Roman", 7.2, 118)
        _caixa(c, 318, py, 156, 24, 8)
        _texto(c, 396, py + 17, val, "Times-BoldItalic", 8.6, 140, (0.1, 0.1, 0.1), centro=True)
    # faixa inferior: emissão e endereço
    fy0 = c.Y(_REF_H)
    _degrade(c, 0, 0, W, c.h(_REF_H - 293), [(0.03, 0.15, 0.50), (0.05, 0.25, 0.70), (0.03, 0.15, 0.50)])
    emi = cfg["emissao"] or _hoje()
    emi = emi.strftime("%d-%m-%Y") if isinstance(emi, (date, datetime)) else str(emi)
    _texto(c, 22, 324, emi, "Helvetica", 6.2, 75, (0.60, 0.78, 1.0))
    _texto(c, 22, 340, "EMISSÃO", "Helvetica-Bold", 7.2, 75, (0.60, 0.78, 1.0))
    for ln, py in zip(cfg["endereco"], (318, 334)):
        _texto(c, 275, py, ln, "Helvetica-BoldOblique", 7.2, 330, (1, 1, 1), centro=True)

def _verso(cv, mm, W, H, m, cfg):
    from reportlab.lib.utils import simpleSplit
    c = _Ctx(cv, mm, W, H, cfg); _fundo(c, "verso", 110)
    _degrade(c, 0, c.Y(46), W, c.h(46), [(0.05, 0.28, 0.72), (0.10, 0.42, 0.85), (0.05, 0.28, 0.72)])
    _texto(c, 251, 29, cfg["igreja_verso"], "Helvetica-Bold", 10, 470, (1, 1, 1), centro=True)
    # avisos
    _caixa(c, 38, 93, 330, 125, 14, 1.0, (0.1, 0.1, 0.1))
    tam, y = 6.8, 122
    for aviso in cfg["avisos_verso"]:
        for ln in simpleSplit(aviso, "Helvetica-Oblique", tam, c.w(305)):
            cv.setFillColorRGB(0.1, 0.1, 0.1); cv.setFont("Helvetica-Oblique", tam); cv.drawString(c.X(52), c.Y(y), ln); y += 21
    _logo(c, 428, 148, 54)
    # versículo
    _caixa(c, 41, 247, 425, 44, 12, 0.8, (0.35, 0.40, 0.55))
    ls = simpleSplit(cfg["versiculo"], "Helvetica-Oblique", 4.6, c.w(405)); y = 263 if len(ls) > 2 else 270
    for ln in ls[:3]:
        cv.setFillColorRGB(0.1, 0.1, 0.1); cv.setFont("Helvetica-Oblique", 4.6); cv.drawCentredString(c.X(253), c.Y(y), ln); y += 12
    # assinatura
    for ln, py in zip(cfg["pastor"], (317, 334)):
        _texto(c, 251, py, ln, "Helvetica-Bold", 8.6, 300, (0.1, 0.1, 0.1), centro=True)

def montar_pdf(itens, obter_foto=lambda mid: None, titulo="Carteirinhas", cfg=None, comprimir=True):
    """itens: lista de dicts (id, nome, numero_identificacao, cargo, nome_pai, nome_mae, data_nascimento, data_batismo).
    Retorna (bytes_do_pdf, total_de_paginas). Ordem: frente e verso de cada pessoa, uma depois da outra (impressão frente e verso).
    comprimir=False só para testes."""
    from reportlab.pdfgen import canvas
    from reportlab.lib.units import mm
    cfg = {**MODELO, **(cfg or {})}
    W, H = cfg["largura_mm"] * mm, cfg["altura_mm"] * mm
    buf = io.BytesIO(); cv = canvas.Canvas(buf, pagesize=(W, H), pageCompression=1 if comprimir else 0)
    cv.setTitle(titulo); cv.setAuthor("Secretaria Geral"); cv.setCreator("Secretaria Geral")
    for m in itens:
        _frente(cv, mm, W, H, m, obter_foto(m["id"]), cfg); cv.showPage()
        _verso(cv, mm, W, H, m, cfg); cv.showPage()
    cv.save()
    return buf.getvalue(), 2 * len(itens)
