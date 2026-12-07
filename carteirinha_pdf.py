"""Gerador do PDF de carteirinhas: UM arquivo, com FRENTE e VERSO de cada membro em páginas consecutivas.

MODELO PROVISÓRIO (estrutura da especificação visual, telas 5 e 6). A arte oficial de cada igreja (logotipo, cores, textos,
dimensões e montagem de impressão dobrável) será fornecida depois e substituirá apenas as duas funções de desenho abaixo
(`_frente` e `_verso`) e as constantes de MODELO. O QR Code NÃO é desenhado: só entra se fizer parte do modelo aprovado.

Dependência: reportlab (traz o Pillow). Importada só ao gerar, para o resto do sistema funcionar mesmo sem ela."""
import io

MODELO = dict(
    largura_mm=85.6, altura_mm=54.0,     # formato de cartão (ISO/IEC 7810 ID-1); cada página = um lado do cartão
    igreja_nome="NOME DA IGREJA",        # provisório: "NOME DA IGREJA" até a igreja fornecer o nome/arte oficial
    cor_faixa=(0.04, 0.14, 0.39),        # azul-marinho do sistema
    rodape_frente="FRENTE — MODELO PROVISÓRIO", rodape_verso="VERSO — MODELO PROVISÓRIO",
    texto_verso="Textos e orientações institucionais definidos pela igreja.",
)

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

def _cabecalho(cv, mm, W, H, nome_igreja):
    cv.setFillColorRGB(*MODELO["cor_faixa"]); cv.rect(0, H - 10 * mm, W, 10 * mm, stroke=0, fill=1)
    cv.setFillColorRGB(1, 1, 1); cv.setFont("Helvetica-Bold", 9); cv.drawCentredString(W / 2, H - 6.4 * mm, nome_igreja)

def _linha(cv, mm, x, y, rotulo, valor, largura, tam=7):
    """Rótulo em negrito + valor; se o valor for longo, reduz a fonte e, no limite, corta com reticências."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    cv.setFillColorRGB(0.1, 0.13, 0.3); cv.setFont("Helvetica-Bold", tam); cv.drawString(x, y, rotulo)
    xv = x + stringWidth(rotulo, "Helvetica-Bold", tam) + 1.2 * mm; disp = largura - (xv - x); t = tam; v = str(valor)
    while stringWidth(v, "Helvetica", t) > disp and t > 5: t -= 0.5
    while stringWidth(v, "Helvetica", t) > disp and len(v) > 1: v = v[:-2] + "…"
    cv.setFont("Helvetica", t); cv.drawString(xv, y, v)

def _frente(cv, mm, W, H, m, foto, cfg):
    from reportlab.lib.utils import ImageReader, simpleSplit
    _cabecalho(cv, mm, W, H, cfg["igreja_nome"])
    fx, fy, fw, fh = 5 * mm, 8 * mm, 24 * mm, 32 * mm       # moldura 3:4 da foto
    if foto:
        cv.drawImage(ImageReader(io.BytesIO(foto)), fx, fy, fw, fh)
    else:
        cv.setFillColorRGB(0.93, 0.95, 0.99); cv.rect(fx, fy, fw, fh, stroke=0, fill=1)
        cv.setFillColorRGB(0.5, 0.56, 0.7); cv.setFont("Helvetica-Bold", 8); cv.drawCentredString(fx + fw / 2, fy + fh / 2 - 1, "FOTO")
    cv.setStrokeColorRGB(0.7, 0.76, 0.9); cv.setLineWidth(0.4); cv.rect(fx, fy, fw, fh, stroke=1, fill=0)
    x, larg = 32 * mm, W - 32 * mm - 4 * mm
    cv.setFillColorRGB(0.11, 0.36, 1); cv.setFont("Helvetica-Bold", 7.5); cv.drawString(x, H - 15 * mm, "CARTÃO DE MEMBRO")
    cv.setFillColorRGB(0.07, 0.13, 0.31); cv.setFont("Helvetica-Bold", 9.5)
    y = H - 21 * mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    ls = simpleSplit(m["nome"], "Helvetica-Bold", 9.5, larg)
    if len(ls) > 2:   # nome muito longo: 2 linhas, com reticências (nunca corta em silêncio)
        ls = ls[:2]; ls[1] = ls[1] + "…"
        while stringWidth(ls[1], "Helvetica-Bold", 9.5) > larg and len(ls[1]) > 2: ls[1] = ls[1][:-2] + "…"
    for ln in ls:
        cv.drawString(x, y, ln); y -= 4.2 * mm
    y -= 1.2 * mm
    _linha(cv, mm, x, y, "Identificação:", m["numero_identificacao"], larg, 8); y -= 4.6 * mm
    _linha(cv, mm, x, y, "Cargo:", m["cargo"], larg); y -= 4 * mm
    _linha(cv, mm, x, y, "Congregação:", m["congregacao"] or "–", larg)
    cv.setFillColorRGB(0.5, 0.56, 0.7); cv.setFont("Helvetica", 4.5); cv.drawCentredString(W / 2, 2.2 * mm, cfg["rodape_frente"])

def _verso(cv, mm, W, H, m, cfg):
    from reportlab.lib.utils import simpleSplit
    _cabecalho(cv, mm, W, H, cfg["igreja_nome"])
    cv.setFillColorRGB(0.07, 0.13, 0.31); cv.setFont("Helvetica", 8); y = H / 2 + 4 * mm
    for ln in simpleSplit(cfg["texto_verso"], "Helvetica", 8, W - 16 * mm):
        cv.drawCentredString(W / 2, y, ln); y -= 4 * mm
    cv.setFillColorRGB(0.5, 0.56, 0.7); cv.setFont("Helvetica", 4.5); cv.drawCentredString(W / 2, 2.2 * mm, cfg["rodape_verso"])

def montar_pdf(itens, obter_foto=lambda mid: None, titulo="Carteirinhas", cfg=None, comprimir=True):
    """itens: lista de dicts (id, nome, numero_identificacao, cargo, congregacao). Retorna (bytes_do_pdf, total_de_paginas).
    Ordem: frente e verso de cada pessoa, uma depois da outra (impressão frente e verso). comprimir=False só para testes."""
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
